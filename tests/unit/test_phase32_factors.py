"""Phase 3.2 factor tests: PIT market cap, price, liquidity and risk factors (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from quantlab.factors.compute import compute_factor_panel
from quantlab.factors.registry import factor_definition
from quantlab.portfolio.data import prepare_bars
from tests.helpers import n_business_days

DATES = n_business_days(dt.date(2024, 1, 2), 300)


def _bars(
    symbol: str,
    closes: list[float],
    dates: list[dt.date],
    *,
    amounts: list[float] | None = None,
    volumes: list[float] | None = None,
    turnover: list[float | None] | None = None,
    skip: set[int] | None = None,
) -> pl.DataFrame:
    rows = []
    skip = skip or set()
    for i, (d, c) in enumerate(zip(dates, closes, strict=True)):
        if i in skip:
            continue
        amt = amounts[i] if amounts is not None else 1_000_000.0
        vol = volumes[i] if volumes is not None else 100_000.0
        to = turnover[i] if turnover is not None else None
        rows.append(
            {
                "symbol": symbol,
                "date": d,
                "open": c,
                "high": c * 1.01,
                "low": c * 0.99,
                "close": c,
                "volume": vol,
                "amount": amt,
                "turnover_rate_pct": to,
                "adj_close": c,
            }
        )
    return pl.DataFrame(rows)


def _share_ref(rows: list[dict]) -> dict[str, pl.DataFrame]:
    return {
        "share_capital": pl.DataFrame(rows),
        "list_dates": pl.DataFrame(
            [{"symbol": "A", "list_date": DATES[0]}, {"symbol": "B", "list_date": DATES[0]}]
        ),
        "calendar": DATES,
    }


def test_market_cap_point_in_time_available_date_and_precedence() -> None:
    dates = DATES[:10]
    bars = _bars("A", [10.0 + i for i in range(10)], dates)
    ref = _share_ref(
        [
            # effective earlier but only announced/available on day 3 -> must not be used on day 1-2
            {
                "symbol": "A", "effective_date": dates[0], "available_date": dates[2],
                "total_shares": 100.0, "float_shares": 60.0, "is_estimated": False,
            },
            # estimated row same available_date must lose to the official row above
            {
                "symbol": "A", "effective_date": dates[2], "available_date": dates[2],
                "total_shares": 999.0, "float_shares": 999.0, "is_estimated": True,
            },
            # later change available on day 6
            {
                "symbol": "A", "effective_date": dates[6], "available_date": dates[6],
                "total_shares": 200.0, "float_shares": 120.0, "is_estimated": False,
            },
        ]
    )
    out = compute_factor_panel(
        bars, "market_cap", window_mode="trading_days", calendar=dates, reference=ref
    )
    got = {r["date"]: r["factor_value"] for r in out.to_dicts()}
    assert dates[0] not in got and dates[1] not in got  # no known shares yet
    assert dates[2] in got and got[dates[2]] == pytest.approx(12.0 * 100.0)
    assert got[dates[5]] == pytest.approx(15.0 * 100.0)
    assert got[dates[6]] == pytest.approx(16.0 * 200.0)
    assert got[dates[9]] == pytest.approx(19.0 * 200.0)
    # log_market_cap matches ln(market_cap)
    log_out = compute_factor_panel(
        bars, "log_market_cap", window_mode="trading_days", calendar=dates, reference=ref
    )
    lg = {r["date"]: r["factor_value"] for r in log_out.to_dicts()}
    assert lg[dates[9]] == pytest.approx(math.log(19.0 * 200.0))


def test_market_cap_no_future_backfill_perturbation() -> None:
    dates = DATES[:10]
    bars = _bars("A", [10.0] * 10, dates)
    base_rows = [
        {
            "symbol": "A", "effective_date": dates[0], "available_date": dates[0],
            "total_shares": 100.0, "float_shares": 100.0, "is_estimated": False,
        },
        {
            "symbol": "A", "effective_date": dates[5], "available_date": dates[5],
            "total_shares": 200.0, "float_shares": 200.0, "is_estimated": False,
        },
    ]
    perturbed_rows = [dict(r) for r in base_rows]
    perturbed_rows[-1]["total_shares"] = 99999.0  # future share count perturbed
    base = compute_factor_panel(
        bars, "market_cap", window_mode="trading_days", calendar=dates, reference=_share_ref(base_rows)
    )
    pert = compute_factor_panel(
        bars, "market_cap", window_mode="trading_days", calendar=dates, reference=_share_ref(perturbed_rows)
    )
    b = {r["date"]: r["factor_value"] for r in base.to_dicts()}
    p = {r["date"]: r["factor_value"] for r in pert.to_dicts()}
    for d in dates[:5]:
        assert b[d] == p[d] == pytest.approx(1000.0)
    assert p[dates[5]] == pytest.approx(999990.0)


def test_float_market_cap_prefers_daily_outstanding_share() -> None:
    dates = DATES[:6]
    bars = _bars("A", [10.0] * 6, dates)
    ref = _share_ref(
        [
            {
                "symbol": "A", "effective_date": dates[0], "available_date": dates[0],
                "total_shares": 1000.0, "float_shares": 500.0, "is_estimated": False,
            }
        ]
    )
    # daily outstanding_share: 300 on days 0-2, 400 from day 3
    ref["float_shares_daily"] = pl.DataFrame(
        [
            {"symbol": "A", "date": dates[0], "float_shares": 300.0},
            {"symbol": "A", "date": dates[1], "float_shares": 300.0},
            {"symbol": "A", "date": dates[2], "float_shares": 300.0},
            {"symbol": "A", "date": dates[3], "float_shares": 400.0},
            {"symbol": "A", "date": dates[4], "float_shares": 400.0},
            {"symbol": "A", "date": dates[5], "float_shares": 400.0},
        ]
    )
    out = compute_factor_panel(
        bars, "float_market_cap", window_mode="trading_days", calendar=dates, reference=ref
    )
    got = {r["date"]: r["factor_value"] for r in out.to_dicts()}
    assert got[dates[0]] == pytest.approx(10.0 * 300.0)
    assert got[dates[4]] == pytest.approx(10.0 * 400.0)
    # Without daily rows, falls back to cninfo float_shares
    ref["float_shares_daily"] = pl.DataFrame()
    fb = compute_factor_panel(
        bars, "float_market_cap", window_mode="trading_days", calendar=dates, reference=ref
    )
    assert {r["date"]: r["factor_value"] for r in fb.to_dicts()}[dates[0]] == pytest.approx(10.0 * 500.0)


def test_free_float_market_cap_marked_unavailable_and_returns_empty() -> None:
    defn = factor_definition("free_float_market_cap")
    assert defn.data_availability == "unavailable"
    dates = DATES[:5]
    bars = _bars("A", [10.0] * 5, dates)
    ref = _share_ref(
        [
            {
                "symbol": "A", "effective_date": dates[0], "available_date": dates[0],
                "total_shares": 100.0, "float_shares": 100.0, "is_estimated": False,
            }
        ]
    )
    out = compute_factor_panel(
        bars, "free_float_market_cap", window_mode="trading_days", calendar=dates, reference=ref
    )
    assert out.height == 0


def test_price_factors_hand_reference() -> None:
    dates = DATES[:3]
    a = _bars("A", [2.0, 4.0, 6.0], dates)
    b = _bars("B", [8.0, 10.0, 12.0], dates)
    bars = pl.concat([a, b]).sort(["date", "symbol"])
    raw = compute_factor_panel(bars, "raw_close")
    got = {(r["symbol"], r["date"]): r["factor_value"] for r in raw.to_dicts()}
    assert got[("A", dates[0])] == pytest.approx(2.0)
    assert got[("B", dates[2])] == pytest.approx(12.0)
    lp = compute_factor_panel(bars, "log_price")
    assert {(r["symbol"], r["date"]): r["factor_value"] for r in lp.to_dicts()}[("A", dates[0])] == pytest.approx(math.log(2.0))
    pct = compute_factor_panel(bars, "price_percentile")
    pg = {(r["symbol"], r["date"]): r["factor_value"] for r in pct.to_dicts()}
    # cross-section of 2 values: lower price rank 1/2, higher rank 2/2
    assert pg[("A", dates[0])] == pytest.approx(0.5)
    assert pg[("B", dates[0])] == pytest.approx(1.0)
    assert pg[("A", dates[2])] == pytest.approx(0.5)
    low = compute_factor_panel(bars, "low_price")
    lg = {(r["symbol"], r["date"]): r["factor_value"] for r in low.to_dicts()}
    assert lg[("A", dates[0])] == 1.0  # 2 < 5
    assert lg[("B", dates[0])] == 0.0
    # threshold override
    low10 = compute_factor_panel(bars, "low_price", parameters={"threshold": 10.0})
    lg10 = {(r["symbol"], r["date"]): r["factor_value"] for r in low10.to_dicts()}
    assert lg10[("B", dates[0])] == 1.0
    assert lg10[("B", dates[1])] == 0.0  # 10 is not < 10


def test_liquidity_factors_hand_reference() -> None:
    dates = DATES[:70]
    amounts = [float(1000 + i) for i in range(70)]
    vols = [float(100 + i) for i in range(70)]
    turns = [float(0.5 + 0.01 * i) for i in range(70)]
    bars = _bars("A", [10.0] * 70, dates, amounts=amounts, volumes=vols, turnover=turns)
    med = compute_factor_panel(bars, "amount_median_20")
    mg = {r["date"]: r["factor_value"] for r in med.to_dicts()}
    assert mg[dates[19]] == pytest.approx(float(np.median(amounts[0:20])))
    assert mg[dates[69]] == pytest.approx(float(np.median(amounts[50:70])))
    tm = compute_factor_panel(bars, "turnover_mean_20")
    tg = {r["date"]: r["factor_value"] for r in tm.to_dicts()}
    assert tg[dates[19]] == pytest.approx(float(np.mean(turns[0:20])))
    vm = compute_factor_panel(bars, "volume_mean_20")
    vg = {r["date"]: r["factor_value"] for r in vm.to_dicts()}
    assert vg[dates[19]] == pytest.approx(float(np.mean(vols[0:20])))
    av = compute_factor_panel(bars, "amount_volatility_20")
    ag = {r["date"]: r["factor_value"] for r in av.to_dicts()}
    expected = float(np.std(amounts[0:20], ddof=1) / np.mean(amounts[0:20]))
    assert ag[dates[19]] == pytest.approx(expected)
    a120 = compute_factor_panel(bars, "amount_mean_10")
    assert {r["date"]: r["factor_value"] for r in a120.to_dicts()}[dates[9]] == pytest.approx(
        float(np.mean(amounts[0:10]))
    )


def test_amihud_60_hand_reference() -> None:
    dates = DATES[:70]
    closes = [10.0 * (1.0 + (0.01 if i % 2 else -0.01)) for i in range(70)]
    amounts = [2_000_000.0] * 70
    bars = _bars("A", closes, dates, amounts=amounts)
    out = compute_factor_panel(bars, "amihud_60")
    got = {r["date"]: r["factor_value"] for r in out.to_dicts()}
    # window of 60 valid return observations ending at row 60 => rows 1..60 returns
    rets = [abs(closes[i] / closes[i - 1] - 1.0) / amounts[i] * 1e9 for i in range(1, 61)]
    assert got[dates[60]] == pytest.approx(float(np.mean(rets)), rel=1e-9)


def test_calendar_presence_factors_hand_case() -> None:
    dates = DATES[:300]
    missing_idx = {10, 11, 12, 250, 251, 252}
    bars = _bars("A", [10.0] * 300, dates, skip=missing_idx)
    cal = dates
    susp = compute_factor_panel(
        bars, "suspension_days_60", window_mode="trading_days", calendar=cal
    )
    sg = {r["date"]: r["factor_value"] for r in susp.to_dicts()}
    assert sg[dates[59]] == pytest.approx(3.0)  # window 0..59 includes 10,11,12
    assert sg[dates[60]] == pytest.approx(3.0)  # window 1..60 includes 10,11,12
    assert sg[dates[70]] == pytest.approx(2.0)  # window 11..70 includes 11,12
    assert sg[dates[72]] == pytest.approx(0.0)  # window 13..72 clean
    assert sg[dates[299]] == pytest.approx(3.0)  # window 240..299 includes 250-252
    ratio = compute_factor_panel(
        bars, "recent_missing_ratio", window_mode="trading_days", calendar=cal
    )
    rg = {r["date"]: r["factor_value"] for r in ratio.to_dicts()}
    assert rg[dates[20]] == pytest.approx(3.0 / 20.0)
    assert rg[dates[40]] == pytest.approx(0.0)
    assert rg[dates[255]] == pytest.approx(3.0 / 20.0)  # window 236..255 includes 250-252
    assert rg[dates[280]] == pytest.approx(0.0)
    dsr = compute_factor_panel(
        bars, "days_since_resume", window_mode="trading_days", calendar=cal
    )
    dg = {r["date"]: r["factor_value"] for r in dsr.to_dicts()}
    assert dates[252] not in dg  # missing day not emitted
    assert dg[dates[253]] == pytest.approx(0.0)
    assert dg[dates[254]] == pytest.approx(1.0)
    assert dg[dates[270]] == pytest.approx(270.0 - 252.0 - 1.0)
    # a symbol with no gap in the 250-day window gets the capped value 250
    clean = _bars("B", [10.0] * 300, dates)
    dsr_clean = compute_factor_panel(
        clean, "days_since_resume", window_mode="trading_days", calendar=cal
    )
    cg = {r["date"]: r["factor_value"] for r in dsr_clean.to_dicts()}
    assert cg[dates[260]] == pytest.approx(250.0)
    # valid_observations mode still requires a calendar and returns calendar-based values
    susp_vo = compute_factor_panel(
        bars, "suspension_days_60", window_mode="valid_observations", calendar=cal
    )
    vg = {r["date"]: r["factor_value"] for r in susp_vo.to_dicts()}
    assert vg[dates[65]] == pytest.approx(3.0)


def test_listing_age_hand_case() -> None:
    dates = DATES[:60]
    bars = _bars("A", [10.0] * 60, dates)
    ref = {
        "list_dates": pl.DataFrame([{"symbol": "A", "list_date": dates[10]}]),
        "calendar": dates,
    }
    out = compute_factor_panel(
        bars, "listing_age", window_mode="trading_days", calendar=dates, reference=ref
    )
    got = {r["date"]: r["factor_value"] for r in out.to_dicts()}
    assert dates[9] not in got
    assert got[dates[10]] == pytest.approx(0.0)
    assert got[dates[11]] == pytest.approx(1.0)
    assert got[dates[59]] == pytest.approx(49.0)
    # without reference -> empty (no fabricated ages)
    empty = compute_factor_panel(bars, "listing_age", window_mode="trading_days", calendar=dates)
    assert empty.height == 0


def test_new_factors_prefix_invariance_with_reference() -> None:
    dates = DATES[:300]
    closes = [10.0 + 0.1 * math.sin(i / 5.0) + 0.005 * i for i in range(300)]
    bars = _bars("A", closes, dates, turnover=[1.0] * 300, skip={40, 41, 42})
    bars_b = _bars("B", [8.0 + 0.02 * i for i in range(300)], dates, turnover=[2.0] * 300)
    full = pl.concat([bars, bars_b])
    cutoff = dates[250]
    trunc = full.filter(pl.col("date") <= cutoff)
    ref = {
        "share_capital": pl.DataFrame(
            [
                {"symbol": s, "effective_date": dates[0], "available_date": dates[0],
                 "total_shares": 1000.0 + i, "float_shares": 500.0, "is_estimated": False}
                for i, s in enumerate(("A", "B"))
            ]
        ),
        "float_shares_daily": pl.DataFrame(
            [
                {"symbol": s, "date": d, "float_shares": 400.0 + i}
                for i, s in enumerate(("A", "B")) for d in dates
            ]
        ),
        "list_dates": pl.DataFrame(
            [{"symbol": "A", "list_date": dates[0]}, {"symbol": "B", "list_date": dates[5]}]
        ),
        "calendar": dates,
    }
    for fid in (
        "market_cap", "float_market_cap", "log_market_cap", "log_float_market_cap",
        "raw_close", "log_price", "price_percentile", "low_price", "amount_median_20",
        "turnover_mean_20", "volume_mean_20", "amount_volatility_20",
        "suspension_days_60", "suspension_days_250", "days_since_resume",
        "recent_missing_ratio", "listing_age",
    ):
        f_full = compute_factor_panel(
            full, fid, window_mode="trading_days", calendar=dates, reference=ref
        )
        f_trunc = compute_factor_panel(
            trunc, fid, window_mode="trading_days", calendar=dates, reference=ref
        )
        past = f_full.filter(pl.col("date") <= cutoff)
        assert past.equals(f_trunc), fid


def test_prepare_bars_preserves_turnover_rate() -> None:
    dates = DATES[:5]
    bars = _bars("A", [10.0] * 5, dates, turnover=[1.25, 2.5, None, 0.5, 3.0]).with_columns(
        pl.lit(1.0).alias("signal_factor")
    )
    universe = pl.DataFrame(
        [{"symbol": "A", "list_date": dates[0], "delist_date": None, "exchange": "SZ", "board": "main", "is_delisted": False}]
    )
    prepared, _ = prepare_bars(bars, trade_dates=dates, universe=universe)
    tos = prepared["turnover_rate_pct"].to_list()
    assert tos == [1.25, 2.5, None, 0.5, 3.0]
