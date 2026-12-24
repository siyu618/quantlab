"""Factor framework tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import math

import polars as pl
import pytest

from quantlab.errors import BacktestError
from quantlab.factors import (
    FACTOR_SPECS,
    compute_factor_diagnostics,
    compute_factor_panel,
    factor_cache_path,
    factor_spec,
    factor_version_id,
    list_factors,
    normalize_factor,
)
from tests.helpers import n_business_days


def _bars(days: int = 80, symbols: list[str] | None = None) -> pl.DataFrame:
    dates = n_business_days(dt.date(2024, 1, 2), days)
    symbols = symbols or ["A", "B", "C", "D"]
    rows = []
    for si, sym in enumerate(symbols):
        price = 10.0 + si
        for i, d in enumerate(dates):
            price = round(price * (1.0 + 0.01 * (si - 1.5) + 0.002 * math.sin(i / 3.0)), 4)
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "adj_close": price,
                    "amount": float(1000.0 + i * (10 + si)),
                    "volume": float(500.0 + i * (5 + si)),
                }
            )
    return pl.DataFrame(rows)


def test_factor_registry_and_aliases() -> None:
    names = {f["name"] for f in list_factors()}
    assert names == {
        "reversal_5",
        "reversal_10",
        "reversal_20",
        "momentum_20",
        "momentum_60",
        "volatility_20",
        "amount_mean_20",
        "volume_ratio_20",
    }
    assert normalize_factor("momentum") == "momentum_20"
    assert normalize_factor("low_vol") == "volatility_20"
    assert normalize_factor("reversal") == "reversal_20"
    assert factor_spec("reversal_20").window == 20
    with pytest.raises(ValueError):
        normalize_factor("not_a_factor")


def test_all_factor_formulas_match_hand_calculation() -> None:
    bars = _bars(80, ["A"])
    frame = bars.sort("date")
    adj = frame["adj_close"].to_list()
    amt = frame["amount"].to_list()
    vol = frame["volume"].to_list()

    rev20 = compute_factor_panel(bars, "reversal_20").sort("date")
    assert rev20.height == len(adj) - 20
    for idx, row in enumerate(rev20.to_dicts()):
        t = idx + 20
        assert row["factor_value"] == pytest.approx(-(adj[t] / adj[t - 20] - 1.0))
    mom20 = compute_factor_panel(bars, "momentum_20").sort("date")
    assert mom20["factor_value"][0] == pytest.approx(adj[20] / adj[0] - 1.0)
    mom60 = compute_factor_panel(bars, "momentum_60").sort("date")
    assert mom60.height == len(adj) - 60
    rev5 = compute_factor_panel(bars, "reversal_5").sort("date")
    assert rev5["factor_value"][0] == pytest.approx(-(adj[5] / adj[0] - 1.0))

    vol20 = compute_factor_panel(bars, "volatility_20").sort("date")
    # first row is at observation index 20 (requires 20 returns => 21 prices)
    row0 = vol20.row(0, named=True)
    rets = [adj[i] / adj[i - 1] - 1.0 for i in range(1, 21)]
    window = rets[-20:]
    mean = sum(window) / 20
    expected_std = math.sqrt(sum((x - mean) ** 2 for x in window) / 19)
    assert row0["factor_value"] == pytest.approx(expected_std)
    assert row0["date"] == frame["date"].to_list()[20]
    assert vol20.height == len(adj) - 20

    amt20 = compute_factor_panel(bars, "amount_mean_20").sort("date")
    first = amt20.row(0, named=True)
    idx_a = frame["date"].to_list().index(first["date"])
    assert first["factor_value"] == pytest.approx(sum(amt[idx_a - 19 : idx_a + 1]) / 20.0)

    vr20 = compute_factor_panel(bars, "volume_ratio_20").sort("date")
    first_v = vr20.row(0, named=True)
    idx_v = frame["date"].to_list().index(first_v["date"])
    expected = vol[idx_v] / (sum(vol[idx_v - 20 : idx_v]) / 20.0)
    assert first_v["factor_value"] == pytest.approx(expected)


def test_factor_prefix_invariance_no_lookahead() -> None:
    bars = _bars(70, ["A", "B", "C"])
    dates = sorted(bars["date"].unique().to_list())
    cutoff = dates[45]
    for factor in FACTOR_SPECS:
        full = compute_factor_panel(bars, factor)
        trunc = compute_factor_panel(bars.filter(pl.col("date") <= cutoff), factor)
        full_past = full.filter(pl.col("date") <= cutoff)
        assert full_past.equals(trunc), factor


def test_factor_window_and_min_observations() -> None:
    bars = _bars(40, ["A"])
    vol_half = compute_factor_panel(bars, "volatility_20", min_observations=10)
    assert vol_half.height > compute_factor_panel(bars, "volatility_20").height
    custom = compute_factor_panel(bars, "momentum_20", window=5)
    # window override uses the supplied window (parameterised generic use)
    assert custom.height == 40 - 5
    with pytest.raises(BacktestError):
        compute_factor_panel(bars, "volatility_20", window=1)
    with pytest.raises(BacktestError):
        compute_factor_panel(bars.drop("amount"), "amount_mean_20")
    with pytest.raises(BacktestError):
        compute_factor_panel(bars, "volatility_20", min_observations=25)


def test_factor_version_id_and_cache_path() -> None:
    v1 = factor_version_id("reversal_20", 20, "dv_a", "in_a")
    v2 = factor_version_id("reversal_20", 20, "dv_a", "in_a")
    v3 = factor_version_id("reversal_20", 20, "dv_b", "in_a")
    v4 = factor_version_id("reversal_20", 10, "dv_a", "in_a")
    assert v1 == v2 and v1 != v3 and v1 != v4
    assert v1.startswith("fv_")
    v_min = factor_version_id("volatility_20", 20, "dv_a", "in_a", min_observations=10)
    assert v_min != v1
    assert factor_version_id("volatility_20", 20, "dv_a", "in_a", min_observations=10) == v_min
    p = factor_cache_path(__import__("pathlib").Path("/tmp/art"), "reversal_20", 20, v1)
    assert p.name == f"reversal_20_w20_{v1}.parquet"


def _diagnostic_fixture() -> tuple[pl.DataFrame, pl.DataFrame, list[dt.date]]:
    dates = n_business_days(dt.date(2024, 1, 2), 70)
    symbols = [f"S{i}" for i in range(10)]
    rows_adj = []
    rows_factor = []
    for d in dates:
        for si, sym in enumerate(symbols):
            # forward return from date d to next date increases with symbol index
            base = 10.0 + si
            rows_adj.append({"symbol": sym, "date": d, "adj_close": base})
            rows_factor.append({"symbol": sym, "date": d, "factor_value": float(si)})
    # make forward returns monotone increasing in factor: price grows faster for high si
    adj_rows = []
    for di, d in enumerate(dates):
        for si, sym in enumerate(symbols):
            growth = 1.005 + 0.002 * si
            adj_rows.append({"symbol": sym, "date": d, "adj_close": 10.0 * (growth ** di)})
    adj = pl.DataFrame(adj_rows)
    fp = pl.DataFrame(rows_factor)
    return fp, adj, dates


def test_factor_diagnostics_ic_rankic_and_quantiles() -> None:
    fp, adj, dates = _diagnostic_fixture()
    res = compute_factor_diagnostics(
        fp,
        adj,
        factor="reversal_20",
        calendar=dates,
        window_start=dates[0],
        window_end=dates[-1],
        horizon_days=5,
        sample="monthly",
        quantiles=5,
    )
    assert res["factor"] == "reversal_20"
    assert res["n_dates"] > 0
    assert res["ic"]["mean"] == pytest.approx(1.0, abs=1e-3)
    assert res["rank_ic"]["mean"] == pytest.approx(1.0, abs=1e-6)
    assert res["ic"]["positive_pct"] == 1.0
    assert len(res["quantile_returns"]) == 5
    means = [q["mean_forward_return"] for q in res["quantile_returns"]]
    assert means[-1] > means[0]
    assert res["spread_top_minus_bottom_mean_forward_return"] == pytest.approx(
        means[-1] - means[0], abs=1e-9
    )
    # horizon beyond range should fail cleanly
    with pytest.raises(BacktestError):
        compute_factor_diagnostics(
            fp,
            adj,
            factor="x",
            calendar=dates,
            window_start=dates[-2],
            window_end=dates[-1],
            horizon_days=5,
            sample="monthly",
        )
