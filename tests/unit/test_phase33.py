"""Phase 3.3 unit tests: share-structure factors, PIT delay, nearest matching,
schedule offsets, perturbation invariance and report robustness (synthetic)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from quantlab.experiments.float_cap_pit import perturbation_invariance_summary
from quantlab.factors.compute import compute_factor_panel
from quantlab.factors.share_pit import delay_share_reference
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.selection import matched_random_pick_nearest
from quantlab.universe.calendar import TradingCalendar
from tests.helpers import n_business_days

DATES = n_business_days(dt.date(2024, 1, 2), 100)


def _bars(symbol: str, closes: list[float], dates: list[dt.date]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "symbol": symbol,
                "date": d,
                "open": c,
                "high": c * 1.01,
                "low": c * 0.99,
                "close": c,
                "volume": 100_000.0,
                "amount": 1_000_000.0,
                "turnover_rate_pct": 1.0,
                "adj_close": c,
            }
            for d, c in zip(dates, closes, strict=True)
        ]
    )


def _ref(dates: list[dt.date], rows: list[dict], fsd: list[dict] | None = None) -> dict:
    return {
        "share_capital": pl.DataFrame(rows),
        "float_shares_daily": pl.DataFrame(
            fsd
            or [
                {"symbol": "A", "date": d, "float_shares": 60.0 + (40.0 if i >= 50 else 0.0)}
                for i, d in enumerate(dates)
            ]
        ),
        "list_dates": pl.DataFrame([{"symbol": "A", "list_date": dates[0]}, {"symbol": "B", "list_date": dates[0]}]),
        "calendar": dates,
    }


def test_float_ratio_restricted_ratio_and_share_change_formulas() -> None:
    dates = DATES[:70]
    bars = _bars("A", [10.0 + 0.1 * i for i in range(len(dates))], dates)
    sc = [
        {
            "symbol": "A",
            "effective_date": dates[0],
            "available_date": dates[0],
            "total_shares": 200.0,
            "float_shares": 60.0,
            "is_estimated": False,
        }
    ]
    fsd = [
        {"symbol": "A", "date": d, "float_shares": 60.0}
        for d in dates[:50]
    ] + [{"symbol": "A", "date": d, "float_shares": 90.0} for d in dates[50:]]
    ref = _ref(dates, sc, fsd)
    fr = compute_factor_panel(bars, "float_ratio", window_mode="trading_days", calendar=dates, reference=ref)
    rr = compute_factor_panel(bars, "restricted_ratio", window_mode="trading_days", calendar=dates, reference=ref)
    ch = compute_factor_panel(
        bars, "share_change_60d", window_mode="trading_days", calendar=dates, reference=ref
    )
    fm = {r["date"]: r["factor_value"] for r in fr.to_dicts()}
    rm = {r["date"]: r["factor_value"] for r in rr.to_dicts()}
    cm = {r["date"]: r["factor_value"] for r in ch.to_dicts()}
    assert fm[dates[0]] == pytest.approx(60.0 / 200.0)
    assert rm[dates[0]] == pytest.approx(1.0 - 60.0 / 200.0)
    # daily outstanding share overrides cninfo float shares
    assert fm[dates[60]] == pytest.approx(90.0 / 200.0)
    # share_change_60d at row 60 = 90/60 - 1 = 0.5
    assert cm[dates[60]] == pytest.approx(0.5)
    assert dates[59] not in cm


def test_factor_prefix_invariance_for_new_factors() -> None:
    dates = DATES
    bars = _bars("A", [10.0 + 0.1 * i for i in range(len(dates))], dates)
    sc = [
        {"symbol": "A", "effective_date": dates[0], "available_date": dates[0],
         "total_shares": 200.0, "float_shares": 60.0, "is_estimated": False}
    ]
    ref = _ref(dates, sc)
    cutoff = dates[70]
    trunc = bars.filter(pl.col("date") <= cutoff)
    for fid in ("float_ratio", "restricted_ratio", "share_change_60d"):
        full = compute_factor_panel(bars, fid, window_mode="trading_days", calendar=dates, reference=ref)
        tr = compute_factor_panel(trunc, fid, window_mode="trading_days", calendar=dates, reference=ref)
        assert full.filter(pl.col("date") <= cutoff).equals(tr), fid


def test_delay_share_reference_moves_availability_and_changes_ratio_timing() -> None:
    dates = DATES[:60]
    bars = _bars("A", [10.0] * len(dates), dates)
    sc = [
        {"symbol": "A", "effective_date": dates[0], "available_date": dates[0],
         "total_shares": 100.0, "float_shares": 50.0, "is_estimated": False},
        {"symbol": "A", "effective_date": dates[30], "available_date": dates[30],
         "total_shares": 100.0, "float_shares": 80.0, "is_estimated": False},
    ]
    fsd = [{"symbol": "A", "date": d, "float_shares": 50.0} for d in dates[:30]] + [
        {"symbol": "A", "date": d, "float_shares": 80.0} for d in dates[30:]
    ]
    ref = _ref(dates, sc, fsd)
    delayed = delay_share_reference(ref, 5, dates)
    assert delayed is not None
    base = compute_factor_panel(bars, "float_ratio", window_mode="trading_days", calendar=dates, reference=ref)
    dly = compute_factor_panel(bars, "float_ratio", window_mode="trading_days", calendar=dates, reference=delayed)
    bm = {r["date"]: r["factor_value"] for r in base.to_dicts()}
    dm = {r["date"]: r["factor_value"] for r in dly.to_dicts()}
    # base switches at row 30; delayed switches 5 trading days later at row 35
    assert bm[dates[30]] == pytest.approx(0.80)
    assert dm[dates[30]] == pytest.approx(0.50)
    assert dm[dates[35]] == pytest.approx(0.80)


def test_delay_share_reference_no_lookahead_beyond_delay() -> None:
    dates = DATES[:20]
    fsd = [{"symbol": "A", "date": dates[10], "float_shares": 999.0}]
    ref = _ref(
        dates,
        [{"symbol": "A", "effective_date": dates[0], "available_date": dates[0],
          "total_shares": 100.0, "float_shares": 50.0, "is_estimated": False}],
        fsd,
    )
    delayed = delay_share_reference(ref, 3, dates)
    assert delayed is not None
    row = delayed["float_shares_daily"].filter(pl.col("float_shares") == 999.0)
    assert row["date"].to_list() == [dates[13]]


def test_nearest_matching_picks_closest_and_flags_unmatched() -> None:
    # candidate columns 10..14; target col 0 value 0.0; candidates 10:0.0, 11:0.9, ...
    cand_cols = np.array([10, 11, 12, 13])
    tgt_cols = np.array([0])
    tgt_vals = [np.array([0.0])]
    cand_vals = [np.array([0.0, 0.1, 0.9, 0.95])]
    picked, stats = matched_random_pick_nearest(
        target_cols=tgt_cols,
        candidate_cols=cand_cols,
        target_values=tgt_vals,
        candidate_values=cand_vals,
        seed=0,
        signal_date=dt.date(2024, 1, 2),
        n_pick=1,
    )
    assert picked.tolist() == [10]
    assert stats["nearest_picked"] == 1 and stats["unmatched"] == 0
    # max_distance tighter than nearest possible distance -> unmatched
    picked2, stats2 = matched_random_pick_nearest(
        target_cols=np.array([0]),
        candidate_cols=np.array([10, 11]),
        target_values=[np.array([0.0])],
        candidate_values=[np.array([0.0, 1.0])],
        seed=1,
        signal_date=dt.date(2024, 1, 2),
        n_pick=1,
        max_distance=0.1,
    )
    # candidates rank to 0.25 and 0.75; target rank = 0 -> distance 0.25 (>0.1 => unmatched)
    assert picked2.tolist() == []
    assert stats2["unmatched"] == 1


def test_nearest_matching_respects_industry_when_available() -> None:
    tgt_cols = np.array([0])
    cand_cols = np.array([10, 11])
    picked, stats = matched_random_pick_nearest(
        target_cols=tgt_cols,
        candidate_cols=cand_cols,
        target_values=[np.array([0.0])],
        candidate_values=[np.array([0.0, 0.01])],
        target_industry=np.array(["B"]),
        candidate_industry=np.array(["A", "B"]),
        seed=0,
        signal_date=dt.date(2024, 1, 2),
        n_pick=1,
    )
    # closer candidate 10 is industry A; must pick same-industry 11
    assert picked.tolist() == [11]
    assert stats["industry_mismatch"] == 0


def test_nearest_matching_excludes_targets_from_pool() -> None:
    picked, stats = matched_random_pick_nearest(
        target_cols=np.array([0, 1]),
        candidate_cols=np.array([0, 1, 2]),
        target_values=[np.array([0.0, 0.1])],
        candidate_values=[np.array([0.0, 0.1, 0.2])],
        seed=0,
        signal_date=dt.date(2024, 1, 2),
        n_pick=2,
    )
    assert picked.tolist() == [2]  # targets are excluded from the pool -> one peer left
    assert stats["nearest_picked"] == 1 and stats["unmatched"] == 1


def test_rebalance_schedule_offsets_and_phases() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 140)
    cal = TradingCalendar(tuple(dates))
    base = cal.rebalance_execution_dates(start=dates[0], end=dates[-1], frequency="weekly")
    off = cal.rebalance_execution_dates(start=dates[0], end=dates[-1], frequency="weekly", day_offset=2)
    assert len(base) == len(off)
    for (d0, _p0), (d2, p2) in zip(base, off, strict=True):
        assert d2 >= d0
        assert p2 is not None and p2 < d2
        # same ISO week
        assert d2.isocalendar()[:2] == d0.isocalendar()[:2]
    monthly_last = cal.rebalance_execution_dates(
        start=dates[0], end=dates[-1], frequency="monthly", anchor="last"
    )
    assert len(monthly_last) >= 5
    for d, prev in monthly_last:
        assert prev is not None and prev < d
        # last trading day of the month within the calendar
        nxt = [x for x in dates if x > d]
        assert not nxt or (nxt[0].month != d.month)
    quarter_phase = cal.rebalance_execution_dates(
        start=dates[0], end=dates[-1], frequency="quarterly", months=(2, 5, 8, 11)
    )
    assert quarter_phase
    assert all(d.month in (2, 5, 8, 11) for d, _ in quarter_phase)


def test_config_validation_new_phase33_fields() -> None:
    with pytest.raises(ValueError):
        PortfolioConfig(max_listing_days=100, min_listing_days=500)
    with pytest.raises(ValueError):
        PortfolioConfig(float_share_delay_days=-1)
    with pytest.raises(ValueError):
        PortfolioConfig(rebalance_anchor="bad")
    c = PortfolioConfig(
        strategy="matched_random", factor="",
        match_variables=("market_cap", "listing_age"),
        match_buckets=100, match_method="nearest",
        match_target_factor="float_market_cap", match_max_distance=0.25,
    )
    assert c.match_method == "nearest"
    with pytest.raises(ValueError):
        PortfolioConfig(match_target_factor="free_float_market_cap", strategy="matched_random", factor="", match_variables=("market_cap",))


def test_synthetic_future_perturbation_invariance() -> None:
    res = perturbation_invariance_summary()
    assert res["all_identical"] is True
    for name, check in res["checks"].items():
        assert check["identical_before_cutoff"] is True, name


def test_validation_sample_includes_delisted_symbols_absent_from_stock_list() -> None:
    from quantlab.experiments.float_shares_audit import select_validation_sample

    sl = pl.DataFrame(
        [
            {"symbol": f"60{i:04d}", "exchange": "SH", "board": "main", "list_date": dt.date(2010, 1, 1), "name": "X"}
            for i in range(30)
        ]
    )
    dl = pl.DataFrame(
        [
            {"symbol": "600999", "name": "OLD", "exchange": "SH", "list_date": dt.date(2000, 1, 1), "delist_date": dt.date(2019, 1, 1), "source": "t"},
            {"symbol": "000999", "name": "OLD2", "exchange": "SZ", "list_date": dt.date(2000, 1, 1), "delist_date": dt.date(2020, 1, 1), "source": "t"},
        ]
    )
    frames = {
        "stock_list": sl,
        "delistings": dl,
        "float_shares_daily": pl.DataFrame(),
        "share_capital": pl.DataFrame(),
        "calendar": [],
    }
    s = select_validation_sample(frames, random_n=10)
    assert len(s["categories"]["delisted"]) == 2
    assert "600999" in s["symbols"] and "000999" in s["symbols"]


def test_batch_context_reference_kinds_cover_share_structure_factors() -> None:
    from quantlab.experiments.batch import FLOAT_DAILY_FACTOR_KINDS, REFERENCE_FACTOR_KINDS

    for f in ("float_ratio", "restricted_ratio", "share_change_60d", "float_market_cap"):
        assert f in REFERENCE_FACTOR_KINDS
    for f in ("float_ratio", "restricted_ratio", "share_change_60d"):
        assert f in FLOAT_DAILY_FACTOR_KINDS


def test_batch_config_factor_names_include_matched_random_target() -> None:
    """Regression: batch matched_random must request the target factor's PIT
    reference (e.g. float_market_cap) even when matching variables are
    non-reference factors (amount_mean_20 / raw_close / volatility_20 / industry)."""
    from quantlab.experiments.batch import config_factor_names
    from quantlab.portfolio.config import PortfolioConfig
    from quantlab.portfolio.runner import _config_factor_names

    for var in ("amount_mean_20", "raw_close", "volatility_20", "industry", "market_cap"):
        cfg = PortfolioConfig(
            strategy="matched_random",
            factor="",
            match_variables=(var,),
            match_target_factor="float_market_cap",
        )
        names = config_factor_names(cfg)
        assert "float_market_cap" in names
        if var != "industry":
            assert var in names
        assert sorted(names) == sorted(_config_factor_names(cfg))


def test_batch_config_factor_names_request_float_reference_for_exp12_variants() -> None:
    """All exp12 matching variants need both reference and float-daily factors
    so the matched_random target (float_market_cap) is C's actual PIT series."""
    from quantlab.experiments.batch import (
        FLOAT_DAILY_FACTOR_KINDS,
        REFERENCE_FACTOR_KINDS,
        config_factor_names,
    )
    from quantlab.portfolio.config import PortfolioConfig

    variants = [
        (), ("market_cap",), ("float_market_cap",), ("industry",), ("listing_age",),
        ("raw_close",), ("volatility_20",), ("amount_mean_20",),
        ("market_cap", "industry"), ("market_cap", "listing_age"),
        ("market_cap", "industry", "amount_mean_20"),
    ]
    for vars_ in variants:
        if not vars_:
            continue
        cfg = PortfolioConfig(
            strategy="matched_random", factor="", match_variables=vars_,
            match_target_factor="float_market_cap", match_method="nearest",
        )
        names = config_factor_names(cfg)
        assert any(n in REFERENCE_FACTOR_KINDS for n in names), vars_
        assert any(n in FLOAT_DAILY_FACTOR_KINDS for n in names), vars_
        assert "float_market_cap" in names


def test_assign_quality_label_requires_both_cninfo_thresholds() -> None:
    from quantlab.experiments.float_shares_audit import assign_quality_label

    # within_10pct ok but within_1pct too low → unknown (definition uses AND)
    cn = {"n_dates": 50, "within_10pct": 0.95, "within_1pct": 0.5}
    assert assign_quality_label(cn_r=cn, tc_r=None, is_estimated=False, has_daily_float=True) == "unknown"
    cn2 = {"n_dates": 50, "within_10pct": 0.95, "within_1pct": 0.85}
    assert assign_quality_label(cn_r=cn2, tc_r=None, is_estimated=False, has_daily_float=True) == "verified"
    tc = {"n_dates": 5, "within_5pct": 0.8}
    assert assign_quality_label(cn_r=None, tc_r=tc, is_estimated=False, has_daily_float=True) == "verified"
    assert assign_quality_label(cn_r=cn2, tc_r=None, is_estimated=True, has_daily_float=True) == "estimated"
    assert assign_quality_label(cn_r=cn2, tc_r=None, is_estimated=False, has_daily_float=False) == "unknown"


def test_matched_bucket_quality_counts_fallbacks_and_shortfall() -> None:
    from quantlab.experiments.phase33_groups import _matched_picked_total, _matched_unmatched

    mr = {"exact": 28, "fallback_first_var": 1, "fallback_uniform": 1, "targets": 30}
    assert _matched_picked_total(mr) == 30.0
    assert _matched_unmatched(mr, 30.0, 30.0) == 0.0
    mr2 = {"exact": 20, "fallback_first_var": 0, "fallback_uniform": 0, "targets": 30}
    assert _matched_picked_total(mr2) == 20.0
    assert _matched_unmatched(mr2, 20.0, 30.0) == 10.0
