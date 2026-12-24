"""Audit/coverage report tests with synthetic TEST DATA."""

from __future__ import annotations

import datetime as dt
import json

import polars as pl

from quantlab import schemas
from quantlab.data.audit import collect_report, render_markdown, write_reports
from quantlab.providers.base import FetchResult, SourceCall
from quantlab.storage.store import DataStore
from tests.helpers import bars_from_closes, business_days


def _save(store: DataStore, dataset: str, frame: pl.DataFrame, partition_key: str) -> None:
    frame = schemas.normalize_frame(frame, schemas.SPECS[dataset])
    call = SourceCall(
        dataset=dataset,
        function=f"{dataset}_fetch",
        params={},
        fetched_at="2024-01-01T00:00:00+00:00",
        status="ok",
        rows=frame.height,
    )
    res = FetchResult(dataset=dataset, standard=frame, calls=[call])
    store.save_fetch_result(
        res, run_id="seed", provider_id="synthetic_test==0", partition_key=partition_key,
        provider_name="synthetic_test",
    )


def test_completeness_and_missing_classification(store: DataStore) -> None:
    cal_dates = business_days(dt.date(2024, 1, 2), dt.date(2024, 1, 31))
    cal = pl.DataFrame({"trade_date": cal_dates}, schema={"trade_date": pl.Date})
    _save(store, "trade_calendar", cal, "all")

    as_of = dt.date(2024, 1, 31)
    stock_list = pl.DataFrame(
        {
            "symbol": ["600001", "000002"],
            "name": ["Synthetic A", "Synthetic B"],
            "exchange": ["SH", "SZ"],
            "board": ["main", "main"],
            "list_date": [dt.date(2024, 1, 10), dt.date(1991, 1, 1)],
            "as_of_date": [as_of, as_of],
            "source": ["synthetic_test:stock_list"] * 2,
        },
        schema=schemas.SPECS["stock_list"].schema,
    )
    _save(store, "stock_list", stock_list, "all")
    delistings = pl.DataFrame(
        {
            "symbol": ["000003"],
            "name": ["Synthetic Delisted"],
            "exchange": ["SZ"],
            "list_date": [dt.date(2000, 1, 1)],
            "delist_date": [dt.date(2024, 1, 20)],
            "source": ["synthetic_test:delistings"],
        },
        schema=schemas.SPECS["delistings"].schema,
    )
    _save(store, "delistings", delistings, "all")

    def bars(sym: str, dates: list[dt.date]) -> pl.DataFrame:
        return bars_from_closes(dates, [10.0 + i * 0.01 for i in range(len(dates))], symbol=sym)

    # 600001: listed Jan 10, complete from listing (Jan 2..9 = not_yet_listed, not missing).
    a_dates = [d for d in cal_dates if d >= dt.date(2024, 1, 10)]
    _save(store, "stock_bars", bars("600001", a_dates), "symbol=600001")
    # 000002: missing Jan 10 (recorded suspension) and Jan 11 (unclassified).
    b_dates = [d for d in cal_dates if d not in (dt.date(2024, 1, 10), dt.date(2024, 1, 11))]
    _save(store, "stock_bars", bars("000002", b_dates), "symbol=000002")
    # 000003: delisted Jan 20; bars stop Jan 15 -> 4 missing listed-window days,
    # then already_delisted days after Jan 20 are excluded from the denominator.
    c_dates = [d for d in cal_dates if d <= dt.date(2024, 1, 15)]
    _save(store, "stock_bars", bars("000003", c_dates), "symbol=000003")
    susp = pl.DataFrame(
        {
            "symbol": ["000002"],
            "name": ["Synthetic B"],
            "exchange": ["SZ"],
            "market": ["深交所主板"],
            "suspend_start": [dt.date(2024, 1, 10)],
            "suspend_end": [dt.date(2024, 1, 10)],
            "resume_date": [dt.date(2024, 1, 11)],
            "duration_label": ["停牌一天"],
            "reason": ["synthetic"],
            "source": ["synthetic_test:suspensions"],
            "coverage_note": ["synthetic_test"],
        },
        schema=schemas.SPECS["suspensions"].schema,
    )
    _save(store, "suspensions", susp, "all")

    now = dt.datetime(2024, 1, 31, 8, 0, tzinfo=dt.UTC)  # 16:00 CST, Jan 31 closed
    report = collect_report(store, now=now)
    comp = report["bars"]["completeness"]["stock_bars"]
    assert comp["symbols_with_bars"] == 3
    not_yet = [d for d in cal_dates if d < dt.date(2024, 1, 10)]
    already = [d for d in cal_dates if d > dt.date(2024, 1, 20)]
    assert comp["not_yet_listed_days"] == len(not_yet)
    assert comp["already_delisted_days"] == len(already)
    assert comp["suspension_recorded_days"] == 1
    assert comp["missing_unclassified_days"] == 5  # 000002 Jan 11 + 000003 Jan 16..19
    assert comp["missing_days"] == comp["suspension_recorded_days"] + comp["missing_unclassified_days"]
    assert comp["expected_listed_days"] == (
        len(a_dates) + len(cal_dates) + len([d for d in cal_dates if d <= dt.date(2024, 1, 20)])
    )
    assert report["reference"]["current_stocks"] == 2
    assert report["reference"]["delistings"] == 1
    assert report["quality"]["stock_bars"]["duplicate_rows"] == 0
    md = render_markdown(report)
    assert "suspension recorded" in md
    assert "not yet listed" in md
    assert "already delisted" in md

    paths = write_reports(store, report, kind="data_coverage")
    assert paths["markdown"].endswith(".md")
    assert paths["markdown_latest"].endswith("data_coverage_latest.md")
    from pathlib import Path

    payload = json.loads(Path(paths["json_latest"]).read_text())
    assert payload["bars"]["completeness"]["stock_bars"]["suspension_recorded_days"] == 1
    html_text = Path(paths["html_latest"]).read_text()
    assert "<table>" in html_text and "quantlab data coverage" in html_text
