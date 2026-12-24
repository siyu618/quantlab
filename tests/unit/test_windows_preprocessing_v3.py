"""Factor window-mode (trading_days vs valid_observations) and preprocessing tests."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from quantlab.errors import BacktestError
from quantlab.factors import (
    FactorWindowConfig,
    NeutralizationUnavailableError,
    PreprocessConfig,
    preprocess_panel,
)
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.factors.registry import factor_definition
from quantlab.research.neutralization import exposure_availability, neutralize
from tests.helpers import n_business_days


def _gap_bars(gap_start: int = 25, gap_end: int = 44, days: int = 100) -> tuple[pl.DataFrame, list[dt.date]]:
    dates = n_business_days(dt.date(2023, 1, 2), days)
    rows = []
    for i, d in enumerate(dates):
        if gap_start <= i <= gap_end:
            continue
        price = round(10.0 * (1.0 + 0.01 * i + 0.002 * math.sin(i / 3.0)), 6)
        rows.append(
            {
                "symbol": "A",
                "date": d,
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1000.0 + i,
                "amount": price * (1000.0 + i),
                "adj_close": price,
                "signal_factor": 1.0,
            }
        )
    return pl.DataFrame(rows), dates


def _prices(dates: list[dt.date]) -> dict[dt.date, float]:
    return {
        d: round(10.0 * (1.0 + 0.01 * i + 0.002 * math.sin(i / 3.0)), 6)
        for i, d in enumerate(dates)
    }


def test_valid_observations_vs_trading_days_after_gap() -> None:
    bars, dates = _gap_bars()
    prices = _prices(dates)
    valid = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=None),
    )
    dense = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", max_calendar_span=None),
        calendar=dates,
    )
    vmap = {r["date"]: r for r in valid.to_dicts()}
    dmap = {r["date"]: r for r in dense.to_dicts()}
    # valid_observations: resume day looks back 20 valid bars = index 5 (before gap)
    d45 = dates[45]
    assert d45 in vmap
    assert vmap[d45]["factor_value"] == pytest.approx(-(prices[d45] / prices[dates[5]] - 1.0))
    assert vmap[d45]["window_start_date"] == dates[5]
    assert vmap[d45]["window_span_days"] == (dates[45] - dates[5]).days
    # trading_days: 20 trading days back is date[25], which is missing -> absent
    assert d45 not in dmap
    for i in range(45, 65):
        assert dates[i] not in dmap
    # index 65 looks back exactly 20 trading days to index 45 (present)
    assert dates[65] in dmap
    assert dmap[dates[65]]["factor_value"] == pytest.approx(-(prices[dates[65]] / prices[dates[45]] - 1.0))
    # pre-gap dates exist in both modes
    for i in range(20, 25):
        assert dates[i] in vmap and dates[i] in dmap
        assert vmap[dates[i]]["factor_value"] == pytest.approx(dmap[dates[i]]["factor_value"])


def test_max_calendar_span_blocks_long_suspension_lookback() -> None:
    bars, dates = _gap_bars()
    # valid mode with a 30-calendar-day cap drops the 40-business-day stretched window
    capped = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=30),
    )
    cmap = {r["date"] for r in capped.to_dicts()}
    assert dates[45] not in cmap
    assert dates[99] in cmap
    # without cap the long lookback exists but is flagged stale
    uncapped = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=None),
    )
    umap = {r["date"]: r for r in uncapped.to_dicts()}
    assert umap[dates[45]]["stale_flag"] is True
    assert umap[dates[45]]["window_span_days"] > 30
    # a half-year gap is never silently treated as a 20-trading-day lookback
    long_bars, long_dates = _gap_bars(gap_start=30, gap_end=200, days=260)
    long_valid = compute_factor_panel_ex(
        long_bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=52),
    )
    lmap = {r["date"]: r for r in long_valid.to_dicts()}
    assert long_dates[201] not in lmap or lmap[long_dates[201]]["window_span_days"] <= 52
    uncapped_long = compute_factor_panel_ex(
        long_bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=None),
    )
    ulmap = {r["date"]: r for r in uncapped_long.to_dicts()}
    assert long_dates[201] in ulmap
    assert ulmap[long_dates[201]]["stale_flag"] is True
    assert ulmap[long_dates[201]]["window_span_days"] > 180


def test_trading_days_carry_and_staleness_policy() -> None:
    bars, dates = _gap_bars()
    prices = _prices(dates)
    # missing_policy=drop with max_staleness>0 still drops
    drop = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", missing_policy="drop",
                                         max_staleness=5, max_calendar_span=None),
        calendar=dates,
    )
    assert dates[45] not in {r["date"] for r in drop.to_dicts()}
    # carry with max_staleness=1: date45 may use last bar at index 24 (1 trading row stale)
    carry1 = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", missing_policy="carry",
                                         max_staleness=1, max_calendar_span=None),
        calendar=dates,
    )
    c1 = {r["date"]: r for r in carry1.to_dicts()}
    assert dates[45] in c1
    assert c1[dates[45]]["factor_value"] == pytest.approx(-(prices[dates[45]] / prices[dates[24]] - 1.0))
    assert c1[dates[45]]["stale_flag"] is True
    assert c1[dates[45]]["window_start_date"] == dates[24]
    # date50 needs target row 30 -> last bar row 24, staleness 6 > 1 -> absent
    assert dates[50] not in c1
    # carry with max_staleness=6 allows date50 using index 24
    carry6 = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", missing_policy="carry",
                                         max_staleness=6, max_calendar_span=None),
        calendar=dates,
    )
    c6 = {r["date"]: r for r in carry6.to_dicts()}
    assert dates[50] in c6
    assert c6[dates[50]]["factor_value"] == pytest.approx(-(prices[dates[50]] / prices[dates[24]] - 1.0))
    # max_calendar_span still applies to carry
    carry_cap = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", missing_policy="carry",
                                         max_staleness=6, max_calendar_span=10),
        calendar=dates,
    )
    assert dates[50] not in {r["date"] for r in carry_cap.to_dicts()}
    # zero staleness carry equals drop
    carry0 = compute_factor_panel_ex(
        bars, factor_definition("reversal_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", missing_policy="carry",
                                         max_staleness=0, max_calendar_span=None),
        calendar=dates,
    )
    assert {r["date"] for r in carry0.to_dicts()} == {r["date"] for r in drop.to_dicts()}


def test_trading_days_rolling_window_null_handling_and_calendar_requirement() -> None:
    bars, dates = _gap_bars()
    vol = compute_factor_panel_ex(
        bars, factor_definition("volatility_20"),
        window_config=FactorWindowConfig(window_mode="trading_days", max_calendar_span=None),
        calendar=dates,
    )
    vmap = {r["date"] for r in vol.to_dicts()}
    # windows crossing the gap have too few valid returns (null daily returns are skipped)
    for i in range(45, 65):
        assert dates[i] not in vmap
    assert dates[65] in vmap
    with pytest.raises(BacktestError):
        compute_factor_panel_ex(
            bars, factor_definition("volatility_20"),
            window_config=FactorWindowConfig(window_mode="trading_days", max_calendar_span=None),
            calendar=[],
        )


def test_trading_days_matches_valid_observations_without_gaps() -> None:
    dates = n_business_days(dt.date(2023, 1, 2), 120)
    rows = []
    for i, d in enumerate(dates):
        p = round(10.0 + 0.03 * i + 0.2 * math.sin(i / 5.0), 6)
        rows.append({
            "symbol": "A", "date": d, "open": p, "high": p * 1.02, "low": p * 0.98, "close": p,
            "volume": 1000.0 + i, "amount": p * (1000.0 + i), "adj_close": p, "signal_factor": 1.0,
        })
    bars = pl.DataFrame(rows)
    for fid in ("reversal_20", "momentum_20", "volatility_20", "rsi_14", "atr_14", "ma_bias_20"):
        a = compute_factor_panel_ex(bars, factor_definition(fid), window_config=FactorWindowConfig(window_mode="valid_observations", max_calendar_span=9999))
        b = compute_factor_panel_ex(bars, factor_definition(fid), window_config=FactorWindowConfig(window_mode="trading_days", max_calendar_span=9999), calendar=dates)
        assert a.height == b.height, fid
        assert np.allclose(a["factor_value"].to_numpy(), b["factor_value"].to_numpy(), atol=1e-12), fid


# ---------------------------------------------------------------- preprocessing
def _pp_panel() -> pl.DataFrame:
    d1 = dt.date(2024, 1, 2)
    d2 = dt.date(2024, 1, 3)
    vals = [1.0, 2.0, 3.0, 4.0, 100.0]
    rows = [{"symbol": f"S{i}", "date": d1, "factor_value": v} for i, v in enumerate(vals)]
    rows += [{"symbol": f"S{i}", "date": d2, "factor_value": v * -1.0} for i, v in enumerate(vals)]
    return pl.DataFrame(rows)


def test_preprocess_winsorize_methods_manual() -> None:
    panel = _pp_panel()
    d1 = dt.date(2024, 1, 2)
    # MAD: median=3, MAD=1, scale=1.4826, limit 3 => [3-4.4478, 3+4.4478]
    mad = preprocess_panel(panel, PreprocessConfig(winsorize="mad", winsorize_limit=3.0))
    vals = sorted(
        r["factor_value"] for r in mad.frame.filter(pl.col("date") == d1).to_dicts()
    )
    assert vals[-1] == pytest.approx(3.0 + 3.0 * 1.4826)
    assert vals[0] == pytest.approx(1.0)
    # std: mean=22, sample std ~43.44 -> upper clip = mean + 3*std
    std_res = preprocess_panel(panel, PreprocessConfig(winsorize="std", winsorize_limit=1.0))
    arr = np.array([1.0, 2.0, 3.0, 4.0, 100.0])
    upper = arr.mean() + 1.0 * arr.std(ddof=1)
    out = sorted(r["factor_value"] for r in std_res.frame.filter(pl.col("date") == d1).to_dicts())
    assert out[-1] == pytest.approx(upper)
    assert out[:-1] == pytest.approx([1.0, 2.0, 3.0, 4.0])
    # quantile clip 1%: with 5 points, linear quantile 1% and 99% bound 100
    q_res = preprocess_panel(panel, PreprocessConfig(winsorize="quantile", winsorize_quantile=0.01))
    qvals = sorted(r["factor_value"] for r in q_res.frame.filter(pl.col("date") == d1).to_dicts())
    hi = float(np.quantile(arr, 0.99))
    assert qvals[-1] == pytest.approx(hi)
    assert qvals[-1] < 100.0
    # second date is symmetric (negative values)
    qvals2 = sorted(r["factor_value"] for r in q_res.frame.filter(pl.col("date") == dt.date(2024, 1, 3)).to_dicts())
    assert qvals2[0] == pytest.approx(-hi)


def test_preprocess_standardize_methods_manual() -> None:
    panel = pl.DataFrame(
        [
            {"symbol": "A", "date": dt.date(2024, 1, 2), "factor_value": 1.0},
            {"symbol": "B", "date": dt.date(2024, 1, 2), "factor_value": 2.0},
            {"symbol": "C", "date": dt.date(2024, 1, 2), "factor_value": 2.0},
            {"symbol": "D", "date": dt.date(2024, 1, 2), "factor_value": 4.0},
        ]
    )
    z = preprocess_panel(panel, PreprocessConfig(standardize="zscore"))
    arr = np.array([1.0, 2.0, 2.0, 4.0])
    expected = (arr - arr.mean()) / arr.std(ddof=0)
    got = z.frame.sort("symbol")["factor_value"].to_numpy()
    assert np.allclose(got, expected)
    rz = preprocess_panel(panel, PreprocessConfig(standardize="robust_zscore"))
    med = np.median(arr)
    mad = np.median(np.abs(arr - med))
    expected_rz = (arr - med) / (1.4826 * mad)
    assert np.allclose(rz.frame.sort("symbol")["factor_value"].to_numpy(), expected_rz)
    rk = preprocess_panel(panel, PreprocessConfig(standardize="rank"))
    assert rk.frame.sort("symbol")["factor_value"].to_list() == pytest.approx([1.0, 2.5, 2.5, 4.0])
    pr = preprocess_panel(panel, PreprocessConfig(standardize="percentile_rank"))
    assert pr.frame.sort("symbol")["factor_value"].to_list() == pytest.approx([0.25, 0.625, 0.625, 1.0])


def test_preprocess_missing_inf_constant_and_min_obs() -> None:
    d = dt.date(2024, 1, 2)
    panel = pl.DataFrame(
        [
            {"symbol": "A", "date": d, "factor_value": 1.0},
            {"symbol": "B", "date": d, "factor_value": None},
            {"symbol": "C", "date": d, "factor_value": float("inf")},
            {"symbol": "D", "date": d, "factor_value": 3.0},
        ]
    )
    kept = preprocess_panel(panel, PreprocessConfig(missing_policy="keep"))
    assert kept.summary["infinite_values"] == 1
    assert kept.frame.filter(pl.col("symbol") == "C")["factor_value"][0] is None
    dropped = preprocess_panel(panel, PreprocessConfig(missing_policy="drop", min_valid_observations=1))
    assert dropped.frame["symbol"].to_list() == ["A", "D"]
    filled = preprocess_panel(panel, PreprocessConfig(missing_policy="median"))
    # median of finite values [1,3] = 2 fills B
    assert filled.frame.filter(pl.col("symbol") == "B")["factor_value"][0] == pytest.approx(2.0)
    # constant cross-section -> standardized null & counted
    const = pl.DataFrame([{"symbol": s, "date": d, "factor_value": 5.0} for s in ("A", "B", "C")])
    cz = preprocess_panel(const, PreprocessConfig(standardize="zscore"))
    assert cz.summary["constant_dates"] >= 1 or cz.summary["empty_dates"] >= 1
    assert cz.frame["factor_value"].null_count() == 3
    # min valid observations threshold
    small = pl.DataFrame([
        {"symbol": "A", "date": d, "factor_value": 1.0},
        {"symbol": "B", "date": d, "factor_value": 2.0},
    ])
    thr = preprocess_panel(small, PreprocessConfig(min_valid_observations=3))
    assert thr.frame.filter(pl.col("factor_value").is_not_null()).height == 0
    # empty input
    empty = preprocess_panel(small.head(0))
    assert empty.frame.height == 0
    # prefix invariance (no full-sample statistics)
    d2 = dt.date(2024, 1, 3)
    panel2 = pl.concat([
        _pp_panel(),
        pl.DataFrame([{"symbol": f"S{i}", "date": d2, "factor_value": 1000.0 * i} for i in range(5)]),
    ])
    cfg = PreprocessConfig(winsorize="mad", standardize="zscore")
    full = preprocess_panel(panel2, cfg).frame.filter(pl.col("date") < d2).sort(["symbol", "date"])
    prefix = preprocess_panel(panel2.filter(pl.col("date") < d2), cfg).frame.sort(["symbol", "date"])
    assert full.equals(prefix)


def test_preprocess_neutralization_unavailable_and_with_historical_aux(tmp_path) -> None:
    panel = _pp_panel()
    with pytest.raises(NeutralizationUnavailableError):
        preprocess_panel(panel, PreprocessConfig(neutralize="market_cap", missing_policy="keep"))
    with pytest.raises(NeutralizationUnavailableError):
        preprocess_panel(panel, PreprocessConfig(neutralize="industry", missing_policy="keep"))
    with pytest.raises(NeutralizationUnavailableError):
        preprocess_panel(
            panel,
            PreprocessConfig(missing_policy="industry_median"),
        )
    avail = exposure_availability(None)
    assert avail["market_cap"]["available"] is False
    assert avail["industry"]["available"] is False
    assert neutralize(panel, method="market_cap")["status"] == "unavailable"
    # explicit historical aux: industry residual = value - industry mean on that date only
    d1, d2 = dt.date(2024, 1, 2), dt.date(2024, 1, 3)
    aux = pl.DataFrame(
        [{"date": d1, "symbol": f"S{i}", "industry": "X" if i < 2 else "Y", "market_cap": 100.0 + i}
         for i in range(5)]
        + [{"date": d2, "symbol": f"S{i}", "industry": "X" if i < 2 else "Y", "market_cap": 200.0 + i}
           for i in range(5)]
    )
    res = preprocess_panel(panel, PreprocessConfig(neutralize="industry", missing_policy="keep"), aux=aux)
    assert res.neutralization_status == "applied"
    day1 = res.frame.filter(pl.col("date") == d1)
    x_mean = day1.filter(pl.col("symbol").is_in(["S0", "S1"]))["factor_value"].mean()
    assert abs(x_mean) < 1e-12
    y_mean = day1.filter(pl.col("symbol").is_in(["S2", "S3", "S4"]))["factor_value"].mean()
    assert abs(y_mean) < 1e-12
    # no leakage across dates: changing date2 values must not change date1 residuals
    changed = panel.with_columns(
        pl.when(pl.col("date") == d2).then(pl.col("factor_value") * 1000.0).otherwise(pl.col("factor_value")).alias("factor_value")
    )
    res2 = preprocess_panel(changed, PreprocessConfig(neutralize="industry", missing_policy="keep"), aux=aux)
    assert res.frame.filter(pl.col("date") == d1).equals(res2.frame.filter(pl.col("date") == d1))
    # joint industry + market cap residual has approximately zero mean and zero log-cap correlation
    res_joint = preprocess_panel(
        panel, PreprocessConfig(neutralize="industry_market_cap", missing_policy="keep"), aux=aux
    )
    j1 = res_joint.frame.filter(pl.col("date") == d1).sort("symbol")
    assert abs(j1["factor_value"].mean()) < 1e-10
    logcap = np.log([100.0 + i for i in range(5)])
    assert abs(np.corrcoef(logcap, j1["factor_value"].to_numpy())[0, 1]) < 1e-8
    # missing historical exposure metadata
    avail_store = exposure_availability(None)
    assert avail_store["joint"]["available"] is False
