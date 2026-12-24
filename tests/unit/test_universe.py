"""Universe, trading-calendar and tri-state status tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt

import polars as pl

from quantlab.schemas import SPECS
from quantlab.universe.calendar import TradingCalendar
from quantlab.universe.statuses import StatusResolver, TriState
from quantlab.universe.universe import (
    UniverseFilters,
    build_reference_universe,
    evaluate_universe_on_date,
)
from tests.helpers import n_business_days


def test_trading_calendar_rebalance_schedule_handles_holidays() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 40)
    # Remove a Friday to emulate a holiday; weekly rebalance must follow the
    # actual calendar, not assume Friday is a trading day.
    dates = [d for d in dates if d != dt.date(2024, 1, 12)]
    cal = TradingCalendar(tuple(dates))
    assert not cal.is_trading_day(dt.date(2024, 1, 12))
    assert cal.previous_trading_day(dt.date(2024, 1, 15)) == dt.date(2024, 1, 11)
    assert cal.next_trading_day(dt.date(2024, 1, 11)) == dt.date(2024, 1, 15)
    assert cal.listing_days(dt.date(2024, 1, 2), dt.date(2024, 1, 10)) == 7
    weekly = cal.rebalance_execution_dates(
        start=dt.date(2024, 1, 2), end=dates[-1], frequency="weekly"
    )
    # first day plus first trading day of each new ISO week; signal = prev day
    exec_dates = [d for d, _ in weekly]
    assert exec_dates[0] == dt.date(2024, 1, 2)
    assert dt.date(2024, 1, 15) in exec_dates
    for exec_d, prev in weekly:
        if exec_d == dt.date(2024, 1, 2):
            assert prev is None
        else:
            assert prev is not None and prev < exec_d
            assert cal.previous_trading_day(exec_d) == prev
    monthly = cal.rebalance_execution_dates(
        start=dt.date(2024, 1, 2), end=dates[-1], frequency="monthly"
    )
    assert [d for d, _ in monthly] == [dt.date(2024, 1, 2), dt.date(2024, 2, 1)]
    daily = cal.rebalance_execution_dates(
        start=dt.date(2024, 1, 2), end=dt.date(2024, 1, 10), frequency="daily"
    )
    assert len(daily) == 7
    every3 = cal.rebalance_execution_dates(
        start=dt.date(2024, 1, 2), end=dt.date(2024, 1, 12), frequency="every_n", every_n=3
    )
    assert [d for d, _ in every3] == [
        dt.date(2024, 1, 2),
        dt.date(2024, 1, 5),
        dt.date(2024, 1, 10),
    ]


def test_tri_state_status_resolver_and_suspension_boundary() -> None:
    st = pl.DataFrame(
        {
            "symbol": ["000001", "000002"],
            "start_date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2)],
            "end_date": [dt.date(2024, 1, 10), None],
            "st_name": ["ST A", "*ST B"],
            "source": ["synthetic_test", "synthetic_test"],
        },
        schema=SPECS["st_status"].schema,
    )
    limit = pl.DataFrame(
        {
            "symbol": ["000001"],
            "name": ["A"],
            "trade_date": [dt.date(2024, 1, 5)],
            "limit_type": ["up"],
            "close": [10.0],
            "pct_chg_pct": [10.0],
            "turnover_rate_pct": [1.0],
            "amount": [1e8],
            "streak": [1.0],
            "source": ["synthetic_test"],
        },
        schema=SPECS["limit_status"].schema,
    )
    susp = pl.DataFrame(
        {
            "symbol": ["600000"],
            "name": ["C"],
            "exchange": ["SH"],
            "market": ["sse"],
            "suspend_start": [dt.date(2024, 1, 5)],
            "suspend_end": [dt.date(2024, 1, 6)],
            "resume_date": [dt.date(2024, 1, 8)],
            "duration_label": ["x"],
            "reason": ["synthetic"],
            "source": ["synthetic_test"],
            "coverage_note": ["synthetic_test"],
        },
        schema=SPECS["suspensions"].schema,
    )
    r = StatusResolver.from_frames(
        st_status=st,
        limit_status=limit,
        suspensions=susp,
        limit_covered_dates={dt.date(2024, 1, 5)},
        st_covered_exchanges=("SZ",),
    )
    assert r.st_status("000001", dt.date(2024, 1, 5), "SZ") is TriState.TRUE
    assert r.st_status("000001", dt.date(2024, 1, 11), "SZ") is TriState.FALSE
    assert r.st_status("000002", dt.date(2025, 1, 1), "SZ") is TriState.TRUE  # open-ended
    assert r.st_status("600000", dt.date(2024, 1, 5), "SH") is TriState.UNKNOWN
    lim = r.limit_status("000001", dt.date(2024, 1, 5))
    assert lim["covered"] is True and lim["up"] is TriState.TRUE and lim["down"] is TriState.FALSE
    lim_uncovered = r.limit_status("000001", dt.date(2024, 1, 4))
    assert lim_uncovered["covered"] is False
    assert lim_uncovered["up"] is TriState.UNKNOWN
    # Suspension runs through the day before resume_date; resume day is NOT suspended.
    assert r.suspension_status("600000", dt.date(2024, 1, 5)) is TriState.TRUE
    assert r.suspension_status("600000", dt.date(2024, 1, 7)) is TriState.TRUE
    assert r.suspension_status("600000", dt.date(2024, 1, 8)) is TriState.UNKNOWN
    assert r.suspension_status("600000", dt.date(2024, 1, 4)) is TriState.UNKNOWN
    assert r.coverage_summary()["tri_state"].startswith("TRUE | FALSE | UNKNOWN")


def _reference() -> pl.DataFrame:
    sl = pl.DataFrame(
        {
            "symbol": ["000001", "000002", "600000", "300001"],
            "name": ["A", "B", "C", "D"],
            "exchange": ["SZ", "SZ", "SH", "SZ"],
            "board": ["main", "main", "main", "chinext"],
            "list_date": [dt.date(2010, 1, 1), dt.date(2024, 1, 10), dt.date(2010, 1, 1), dt.date(2023, 1, 1)],
            "as_of_date": [dt.date(2024, 12, 31)] * 4,
            "source": ["synthetic_test"] * 4,
        },
        schema=SPECS["stock_list"].schema,
    )
    dl = pl.DataFrame(
        {
            "symbol": ["000003", "000004"],
            "name": ["Old", "FutureDelist"],
            "exchange": ["SZ", "SZ"],
            "list_date": [dt.date(2000, 1, 1), dt.date(2010, 1, 1)],
            "delist_date": [dt.date(2014, 1, 1), dt.date(2024, 6, 30)],
            "source": ["synthetic_test", "synthetic_test"],
        },
        schema=SPECS["delistings"].schema,
    )
    return build_reference_universe(sl, dl)


def test_point_in_time_universe_filters_and_no_lookahead() -> None:
    ref = _reference()
    full_dates = n_business_days(dt.date(2010, 1, 4), 3700)
    full_dates = [d for d in full_dates if d <= dt.date(2024, 1, 31)]
    cal = TradingCalendar(tuple(full_dates))
    date = dt.date(2024, 1, 12)
    bars = pl.DataFrame(
        {
            "symbol": ["000001", "000002", "600000", "300001", "000004"],
            "open": [10.0, 5.0, 8.0, 20.0, 7.0],
            "high": [10.5, 5.2, 8.2, 20.5, 7.2],
            "low": [9.8, 4.9, 7.8, 19.8, 6.8],
            "close": [10.2, 5.1, 0.0, 20.1, 7.1],
            "volume": [1000.0, 0.0, 2000.0, 3000.0, 500.0],
            "amount": [10200.0, 0.0, 0.0, 60300.0, 3550.0],
        }
    )
    st = pl.DataFrame(
        {
            "symbol": ["000001"],
            "start_date": [dt.date(2024, 1, 1)],
            "end_date": [dt.date(2024, 1, 31)],
            "st_name": ["ST A"],
            "source": ["synthetic_test"],
        },
        schema=SPECS["st_status"].schema,
    )
    resolver = StatusResolver.from_frames(st_status=st, st_covered_exchanges=("SZ",))
    filters = UniverseFilters(
        markets=("SH", "SZ"),
        min_listing_days=10,
        exclude_st=True,
        exclude_suspended=True,
        exclude_zero_volume=True,
    )
    out, summary = evaluate_universe_on_date(
        ref,
        date,
        calendar=cal,
        day_bars=bars,
        avg_amount_20={"000001": 10000.0},
        status_resolver=resolver,
        filters=filters,
    )
    rows = {r["symbol"]: r for r in out.to_dicts()}
    # 000001 is ST -> excluded; 000002 listed Jan 10 -> only 5 trading days < 10 -> excluded
    assert "st" in rows["000001"]["reasons"]
    assert "listing_days_below_min" in rows["000002"]["reasons"]
    # 600000 invalid/zero close -> missing bar; 300001 is eligible (SZ non-ST, not suspended)
    assert "missing_bar" in rows["600000"]["reasons"]
    assert rows["300001"]["eligible"] is True
    # 000004 future delist date (2024-06-30) must NOT be anticipated on Jan 12
    assert rows["000004"]["eligible"] is True
    # 000003 old delisted symbol with no bars is not eligible
    assert rows["000003"]["eligible"] is False
    assert summary["eligible"] == 2
    assert summary["mode"] == "research"

    # 000002 zero volume on this date: if its listing_days were met it is excluded for zero volume
    filters2 = UniverseFilters(min_listing_days=0, exclude_suspended=True, exclude_zero_volume=True)
    out2, _ = evaluate_universe_on_date(
        ref, date, calendar=cal, day_bars=bars, status_resolver=resolver, filters=filters2
    )
    r2 = {r["symbol"]: r for r in out2.to_dicts()}
    assert "zero_volume" in r2["000002"]["reasons"]
    assert "suspended_recorded" not in r2["000002"]["reasons"]

    # strict mode excludes SH symbols whose ST status is UNKNOWN
    filters_strict = UniverseFilters(
        markets=("SH", "SZ"), min_listing_days=0, mode="strict", exclude_st=True
    )
    out3, s3 = evaluate_universe_on_date(
        ref, date, calendar=cal, day_bars=bars, status_resolver=resolver, filters=filters_strict
    )
    r3 = {r["symbol"]: r for r in out3.to_dicts()}
    assert "st_unknown_strict" in r3["600000"]["reasons"]
    # 000004 is SZ (ST status known FALSE), future delisting not anticipated -> eligible
    assert r3["000004"]["eligible"] is True
    assert s3["label"] == "strict_point_in_time"
    assert s3["st_unknown_symbols"] >= 1
    # research mode keeps these with an explicit unknown warning
    out4, s4 = evaluate_universe_on_date(
        ref,
        date,
        calendar=cal,
        day_bars=bars,
        status_resolver=resolver,
        filters=UniverseFilters(min_listing_days=0, mode="research"),
    )
    r4 = {r["symbol"]: r for r in out4.to_dicts()}
    assert "st_status_unknown_research" in r4["600000"]["warnings"]
    assert s4["mode"] == "research"

    # Future listing: on a date before list_date, symbol 000002 is not listed.
    early = dt.date(2024, 1, 5)
    out_early, _ = evaluate_universe_on_date(
        ref, early, calendar=cal, day_bars=bars, status_resolver=resolver,
        filters=UniverseFilters(min_listing_days=0),
    )
    re_ = {r["symbol"]: r for r in out_early.to_dicts()}
    assert "not_listed" in re_["000002"]["reasons"]
