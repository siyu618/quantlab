"""Phase 3 factor library tests: metadata, formulas vs independent references,
look-ahead prefix invariance, direction consistency, window modes and edge cases.

All fixtures are synthetic TEST DATA (source `synthetic_test:*` in spirit; no
real market data is used here).
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from quantlab.errors import BacktestError
from quantlab.factors import (
    FactorRegistry,
    FactorStore,
    compute_factor_panel,
    factor_cache_key,
    get_default_registry,
    list_all_factors,
    preprocess_panel,
    resolve_definition,
)
from quantlab.factors.base import FactorError, definition_from_dict
from tests.helpers import n_business_days


def make_bars(days: int = 300, symbols: tuple[str, ...] = ("A", "B", "C")) -> pl.DataFrame:
    dates = n_business_days(dt.date(2023, 1, 2), days)
    rows = []
    for si, sym in enumerate(symbols):
        for i, d in enumerate(dates):
            close = round(10.0 + si + 0.04 * i + 0.25 * math.sin(i / 7.0 + si), 6)
            op = round(close * (1.0 + 0.002 * math.sin(i + si)), 6)
            hi = round(max(op, close) * (1.0 + 0.01 + 0.003 * abs(math.sin(i / 5.0 + si))), 6)
            lo = round(min(op, close) * (1.0 - 0.01 - 0.002 * abs(math.cos(i / 6.0 + si))), 6)
            vol = round(1000.0 + 12.0 * i + 80.0 * math.sin(i / 3.0) + 150.0 * si, 6)
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "open": op,
                    "high": hi,
                    "low": lo,
                    "close": close,
                    "volume": max(vol, 1.0),
                    "amount": abs(close * max(vol, 1.0)),
                    "adj_close": close,
                    "signal_factor": 1.0,
                }
            )
    return pl.DataFrame(rows)


def _series(bars: pl.DataFrame, symbol: str) -> dict[str, list[float]]:
    f = bars.filter(pl.col("symbol") == symbol).sort("date")
    return {c: [float(x) for x in f[c].to_list()] for c in ("open", "high", "low", "close", "volume", "amount", "adj_close")}


def _rolling_corr(x: list[float], y: list[float], i: int, w: int, min_obs: int) -> float | None:
    xs = []
    ys = []
    for k in range(max(0, i - w + 1), i + 1):
        if not (math.isnan(x[k]) or math.isnan(y[k])):
            xs.append(x[k])
            ys.append(y[k])
    n = len(xs)
    if n < min_obs:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((a - mx) ** 2 for a in xs)
    vy = sum((b - my) ** 2 for b in ys)
    if vx <= 0 or vy <= 0:
        return None
    cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys, strict=True))
    return cov / math.sqrt(vx * vy)


def reference_values(bars: pl.DataFrame, factor: str, symbol: str = "A") -> dict[str, float]:
    """Independent pure-Python reference implementation for one symbol."""
    s = _series(bars, symbol)
    dates = bars.filter(pl.col("symbol") == symbol).sort("date")["date"].to_list()
    P = s["adj_close"]
    Op = s["open"]
    Hi = s["high"]
    Lo = s["low"]
    C = s["close"]
    V = s["volume"]
    A = s["amount"]
    n = len(P)
    out: dict[str, float] = {}

    def put(i: int, v: float | None) -> None:
        if v is not None and math.isfinite(v):
            out[dates[i]] = v

    def ret(i: int) -> float:
        return P[i] / P[i - 1] - 1.0

    w_map = {
        "reversal_5": ("reversal", 5), "reversal_10": ("reversal", 10), "reversal_20": ("reversal", 20), "reversal_60": ("reversal", 60),
        "momentum_5": ("momentum", 5), "momentum_20": ("momentum", 20), "momentum_60": ("momentum", 60), "momentum_120": ("momentum", 120), "momentum_250": ("momentum", 250),
        "volatility_5": ("vol", 5), "volatility_20": ("vol", 20), "volatility_60": ("vol", 60),
        "downside_volatility_20": ("dsv", 20), "upside_volatility_20": ("usv", 20),
        "amplitude_20": ("amp", 20),
        "max_drawdown_20": ("mdd", 20), "max_drawdown_60": ("mdd", 60),
        "volume_ratio_5": ("vr", 5), "volume_ratio_20": ("vr", 20),
        "volume_volatility_20": ("vv", 20),
        "amount_mean_5": ("am", 5), "amount_mean_20": ("am", 20), "amount_mean_60": ("am", 60),
        "amihud_20": ("amihud", 20),
        "zero_volume_ratio_20": ("zvr", 20),
        "price_volume_corr_20": ("pvc", 20), "return_volume_corr_20": ("rvc", 20), "price_amount_corr_20": ("pac", 20),
        "ma_bias_5": ("mab", 5), "ma_bias_20": ("mab", 20), "ma_bias_60": ("mab", 60),
        "bollinger_position_20": ("boll", 20),
        "rsi_14": ("rsi", 14), "atr_14": ("atr", 14),
        "high_low_range_20": ("hlr", 20),
    }
    if factor in w_map:
        kind, w = w_map[factor]
        if kind in ("reversal", "momentum"):
            for i in range(w, n):
                r = P[i] / P[i - w] - 1.0
                put(i, -r if kind == "reversal" else r)
        elif kind in ("vol", "dsv", "usv"):
            rets = [ret(i) for i in range(1, n)]
            for i in range(w, n):
                win = rets[i - w : i]
                if kind == "vol":
                    mean = sum(win) / w
                    put(i, math.sqrt(sum((x - mean) ** 2 for x in win) / (w - 1)))
                elif kind == "dsv":
                    put(i, math.sqrt(sum(min(x, 0.0) ** 2 for x in win) / (w - 1)))
                else:
                    put(i, math.sqrt(sum(max(x, 0.0) ** 2 for x in win) / (w - 1)))
        elif kind == "amp":
            amps = [None] + [(Hi[i] - Lo[i]) / P[i - 1] for i in range(1, n)]
            for i in range(w, n):
                win = amps[i - w + 1 : i + 1]
                put(i, sum(win) / w)
        elif kind == "mdd":
            for i in range(w - 1, n):
                win = P[i - w + 1 : i + 1]
                peak = -1e18
                worst = 0.0
                for x in win:
                    peak = max(peak, x)
                    worst = max(worst, 1.0 - x / peak)
                put(i, worst)
        elif kind == "vr":
            for i in range(w, n):
                avg = sum(V[i - w : i]) / w
                put(i, V[i] / avg if avg > 0 else None)
        elif kind == "vv":
            for i in range(w - 1, n):
                win = V[i - w + 1 : i + 1]
                mean = sum(win) / w
                std = math.sqrt(sum((x - mean) ** 2 for x in win) / (w - 1))
                put(i, std / mean if mean > 0 else None)
        elif kind == "am":
            for i in range(w - 1, n):
                put(i, sum(A[i - w + 1 : i + 1]) / w)
        elif kind == "amihud":
            vals = [None] + [abs(ret(i)) / A[i] * 1e9 if A[i] > 0 else None for i in range(1, n)]
            for i in range(w, n):
                win = vals[i - w + 1 : i + 1]
                put(i, sum(win) / w)
        elif kind == "zvr":
            vals = [1.0 if v <= 0 else 0.0 for v in V]
            for i in range(w - 1, n):
                put(i, sum(vals[i - w + 1 : i + 1]) / w)
        elif kind == "pvc":
            for i in range(w - 1, n):
                put(i, _rolling_corr(P, V, i, w, w))
        elif kind == "pac":
            for i in range(w - 1, n):
                put(i, _rolling_corr(P, A, i, w, w))
        elif kind == "rvc":
            rets = [float("nan")] + [ret(i) for i in range(1, n)]
            for i in range(w, n):
                put(i, _rolling_corr(rets, V, i, w, w))
        elif kind == "mab":
            for i in range(w - 1, n):
                ma = sum(P[i - w + 1 : i + 1]) / w
                put(i, P[i] / ma - 1.0 if ma > 0 else None)
        elif kind == "boll":
            for i in range(w - 1, n):
                win = P[i - w + 1 : i + 1]
                ma = sum(win) / w
                sd = math.sqrt(sum((x - ma) ** 2 for x in win) / (w - 1))
                put(i, (P[i] - ma) / (2.0 * sd) if sd > 0 else None)
        elif kind == "rsi":
            diffs = [None] + [P[i] - P[i - 1] for i in range(1, n)]
            for i in range(w, n):
                win = diffs[i - w + 1 : i + 1]
                ag = sum(max(x, 0.0) for x in win) / w
                al = sum(max(-x, 0.0) for x in win) / w
                put(i, 100.0 * ag / (ag + al) if ag + al > 0 else 50.0)
        elif kind == "atr":
            tr = [None] + [max(Hi[i] - Lo[i], abs(Hi[i] - P[i - 1]), abs(Lo[i] - P[i - 1])) for i in range(1, n)]
            for i in range(w, n):
                put(i, sum(tr[i - w + 1 : i + 1]) / w)
        elif kind == "hlr":
            vals = [(Hi[i] - Lo[i]) / P[i] for i in range(n)]
            for i in range(w - 1, n):
                put(i, sum(vals[i - w + 1 : i + 1]) / w)
        return out
    if factor == "momentum_12_1":
        for i in range(250, n):
            put(i, P[i - 20] / P[i - 250] - 1.0)
    elif factor == "close_location_value":
        for i in range(n):
            rng = Hi[i] - Lo[i]
            put(i, ((C[i] - Lo[i]) - (Hi[i] - C[i])) / rng if rng > 0 else None)
    elif factor == "overnight_return":
        for i in range(1, n):
            put(i, Op[i] / P[i - 1] - 1.0)
    elif factor == "intraday_return":
        for i in range(n):
            put(i, C[i] / Op[i] - 1.0)
    else:
        raise AssertionError(f"no reference for {factor}")
    return out


def test_registry_metadata_and_count() -> None:
    rows = list_all_factors()
    assert len(rows) == 61
    ids = {r["factor_id"] for r in rows}
    required = {
        "reversal_5", "reversal_10", "reversal_20", "reversal_60",
        "momentum_5", "momentum_20", "momentum_60", "momentum_120", "momentum_250", "momentum_12_1",
        "volatility_5", "volatility_20", "volatility_60", "downside_volatility_20",
        "upside_volatility_20", "amplitude_20", "max_drawdown_20", "max_drawdown_60",
        "volume_ratio_5", "volume_ratio_20", "amount_mean_5", "amount_mean_20", "amount_mean_60",
        "volume_volatility_20", "amihud_20", "zero_volume_ratio_20",
        "price_volume_corr_20", "return_volume_corr_20", "price_amount_corr_20",
        "close_location_value", "overnight_return", "intraday_return",
        "rsi_14", "ma_bias_5", "ma_bias_20", "ma_bias_60", "bollinger_position_20",
        "atr_14", "high_low_range_20",
        # Phase 3.2 market-cap / price / liquidity / risk factors
        "market_cap", "float_market_cap", "free_float_market_cap",
        "log_market_cap", "log_float_market_cap", "raw_close", "log_price",
        "price_percentile", "low_price", "amount_mean_10", "amount_mean_120",
        "amount_median_20", "turnover_mean_20", "turnover_mean_60", "volume_mean_20",
        "amihud_60", "amount_volatility_20", "suspension_days_60", "suspension_days_250",
        "days_since_resume", "recent_missing_ratio", "listing_age",
    }
    assert required <= ids
    by_id = {r["factor_id"]: r for r in rows}
    assert by_id["free_float_market_cap"]["data_availability"] == "unavailable"
    assert by_id["market_cap"]["data_availability"] == "available"
    for r in rows:
        for key in (
            "factor_id", "name", "display_name", "description", "category", "formula",
            "required_fields", "parameters", "lookback", "min_observations", "direction",
            "frequency", "version", "author", "created_at", "source", "hypothesis",
            "dependency", "implementation_hash",
        ):
            assert key in r and r[key] not in (None, ""), (r["factor_id"], key)
        assert r["direction"] in ("higher_is_better", "lower_is_better")
        assert r["frequency"] == "daily"
        assert len(r["implementation_hash"]) == 16
    categories = {r["category"] for r in rows}
    assert {"momentum_reversal", "volatility", "liquidity", "volume", "price_volume", "technical"} <= categories


def test_factor_yaml_register_export_disable_version_hash(tmp_path: Path) -> None:
    registry = FactorRegistry()
    yaml_text = """
factor_id: custom_rev_7
name: custom_rev_7
display_name: 自定义7日反转
description: custom test factor
category: reversal
formula: "-(adj_close_t / adj_close_(t-7) - 1)"
direction: higher_is_better
frequency: daily
parameters:
  window: 7
  window_mode: trading_days
  min_observations: 7
lookback: 7
min_observations: 7
required_fields:
  - adjusted_close
hypothesis: 短期超跌可能存在均值回归。
source: yaml_test
"""
    p = tmp_path / "custom.yaml"
    p.write_text(yaml_text, encoding="utf-8")
    loaded = registry.load_yaml(p)
    assert len(loaded) == 1
    defn = registry.get("custom_rev_7")
    assert defn.parameters == (("min_observations", 7), ("window", 7), ("window_mode", "trading_days"))
    assert defn.to_dict()["hypothesis"].startswith("短期超跌")
    h1 = defn.implementation_hash
    override = resolve_definition(defn, window=10)
    assert override.implementation_hash != h1
    assert override.lookback == 10
    # version bump changes hash
    bumped = definition_from_dict({**defn.to_dict(), "version": "2.0.0"})
    assert bumped.implementation_hash != h1
    registry.disable("custom_rev_7")
    assert registry.is_disabled("custom_rev_7")
    assert registry.list() == []
    assert len(registry.list(include_disabled=True)) == 1
    registry.enable("custom_rev_7")
    exported = registry.export_yaml("custom_rev_7")
    assert "custom_rev_7" in exported and "implementation_hash" not in exported
    with pytest.raises(FactorError):
        registry.register(defn)
    with pytest.raises(FactorError):
        registry.get("missing_factor")


def test_registry_singleton_and_aliases() -> None:
    reg = get_default_registry()
    assert reg.resolve_id("reversal") == "reversal_20"
    assert reg.resolve_id("mom") == "momentum_20"
    assert reg.resolve_id("rsi_14") == "rsi_14"
    assert reg.count() == 61
    with pytest.raises(FactorError):
        reg.get("unknown_factor_xyz")


@pytest.mark.parametrize("factor", [
    "reversal_5", "reversal_10", "reversal_20", "reversal_60",
    "momentum_5", "momentum_20", "momentum_60", "momentum_120", "momentum_250", "momentum_12_1",
    "volatility_5", "volatility_20", "volatility_60", "downside_volatility_20",
    "upside_volatility_20", "amplitude_20", "max_drawdown_20", "max_drawdown_60",
    "volume_ratio_5", "volume_ratio_20", "volume_volatility_20",
    "amount_mean_5", "amount_mean_20", "amount_mean_60", "amihud_20", "zero_volume_ratio_20",
    "price_volume_corr_20", "return_volume_corr_20", "price_amount_corr_20",
    "close_location_value", "overnight_return", "intraday_return",
    "rsi_14", "ma_bias_5", "ma_bias_20", "ma_bias_60", "bollinger_position_20",
    "atr_14", "high_low_range_20",
])
def test_every_factor_matches_independent_reference(factor: str) -> None:
    bars = make_bars(300, ("A", "B"))
    ref = reference_values(bars, factor, "A")
    got = compute_factor_panel(bars, factor).filter(pl.col("symbol") == "A").sort("date")
    got_map = {r["date"]: r["factor_value"] for r in got.to_dicts()}
    assert set(got_map) == set(ref), f"{factor}: date set mismatch"
    for d, v in ref.items():
        assert got_map[d] == pytest.approx(v, rel=1e-8, abs=1e-9), f"{factor} at {d}: {got_map[d]} != {v}"


def test_reversal_is_negative_momentum_for_same_window() -> None:
    bars = make_bars(120, ("A", "B"))
    for w in (5, 10, 20, 60):
        rev = compute_factor_panel(bars, f"reversal_{w}").sort(["symbol", "date"])
        mom_name = f"momentum_{w}" if w in (5, 20, 60) else "momentum_20"
        mom = compute_factor_panel(bars, mom_name, window=w).sort(["symbol", "date"])
        assert rev["date"].to_list() == mom["date"].to_list()
        assert np.allclose(rev["factor_value"].to_numpy(), -mom["factor_value"].to_numpy(), atol=1e-12)


def test_all_factors_prefix_invariance_no_lookahead() -> None:
    bars = make_bars(300, ("A", "B"))
    dates = sorted(bars["date"].unique().to_list())
    cutoff = dates[270]
    truncated = bars.filter(pl.col("date") <= cutoff)
    for row in list_all_factors():
        fid = row["factor_id"]
        full = compute_factor_panel(bars, fid)
        trunc = compute_factor_panel(truncated, fid)
        full_past = full.filter(pl.col("date") <= cutoff)
        assert full_past.equals(trunc), fid


def test_trading_days_prefix_invariance_all_factors() -> None:
    bars = make_bars(300, ("A", "B"))
    dates = sorted(bars["date"].unique().to_list())
    cutoff = dates[270]
    truncated = bars.filter(pl.col("date") <= cutoff)
    for row in list_all_factors():
        fid = row["factor_id"]
        full = compute_factor_panel(bars, fid, window_mode="trading_days", calendar=dates)
        trunc = compute_factor_panel(truncated, fid, window_mode="trading_days", calendar=dates)
        full_past = full.filter(pl.col("date") <= cutoff)
        assert full_past.equals(trunc), fid


def test_diagnostics_columns_and_edge_cases() -> None:
    bars = make_bars(80, ("A",))
    diag = compute_factor_panel(bars, "volatility_20", return_diagnostics=True)
    assert {"symbol", "date", "factor_value", "window_mode", "window_start_date", "window_span_days", "stale_flag"} <= set(diag.columns)
    assert diag["window_mode"].unique().to_list() == ["valid_observations"]
    # empty input
    empty = compute_factor_panel(bars.head(0), "reversal_20")
    assert empty.height == 0
    # single stock is fine (factor computation is per-symbol)
    single = compute_factor_panel(bars, "reversal_20")
    assert single["symbol"].unique().to_list() == ["A"]
    assert single.height == 60
    # constant prices: return factors = 0, constant cross-sections are handled later in preprocessing
    const_cols = bars.with_columns(
        pl.lit(10.0).alias("open"), pl.lit(10.0).alias("high"), pl.lit(10.0).alias("low"),
        pl.lit(10.0).alias("close"), pl.lit(10.0).alias("adj_close"),
    )
    rev = compute_factor_panel(const_cols, "reversal_20")
    assert np.allclose(rev["factor_value"].to_numpy(), 0.0)
    vol = compute_factor_panel(const_cols, "volatility_20")
    assert np.allclose(vol["factor_value"].to_numpy(), 0.0)
    # constant price-volume correlation has zero variance -> no finite values
    pvc = compute_factor_panel(const_cols, "price_volume_corr_20")
    assert pvc.height == 0
    # new factor available through the legacy entry point
    rsi = compute_factor_panel(bars, "rsi_14")
    assert rsi.height > 0
    # min_observations cannot exceed lookback
    with pytest.raises(BacktestError):
        compute_factor_panel(bars, "volatility_20", min_observations=99)


def test_direction_metadata_matches_economic_direction() -> None:
    reg = get_default_registry()
    assert reg.get("reversal_20").direction == "higher_is_better"
    assert reg.get("momentum_20").direction == "higher_is_better"
    assert reg.get("volatility_20").direction == "lower_is_better"
    assert reg.get("amihud_20").direction == "lower_is_better"
    assert reg.get("zero_volume_ratio_20").direction == "lower_is_better"


def test_factor_store_cache_key_and_layers(tmp_path: Path) -> None:
    k1 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="abc", parameters={"window": 20},
        window_config={"window_mode": "valid_observations"}, data_version="dv1",
        preprocessing_hash="", universe_hash="uh1", dependencies=["adjusted_close"],
    )
    k2 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="abc", parameters={"window": 20},
        window_config={"window_mode": "trading_days"}, data_version="dv1",
        preprocessing_hash="", universe_hash="uh1", dependencies=["adjusted_close"],
    )
    assert k1 != k2
    k3 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="def", parameters={"window": 20},
        window_config={"window_mode": "valid_observations"}, data_version="dv1",
        preprocessing_hash="", universe_hash="uh1", dependencies=["adjusted_close"],
    )
    k4 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="abc", parameters={"window": 10},
        window_config={"window_mode": "valid_observations"}, data_version="dv1",
        preprocessing_hash="", universe_hash="uh1", dependencies=["adjusted_close"],
    )
    k5 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="abc", parameters={"window": 20},
        window_config={"window_mode": "valid_observations"}, data_version="dv1",
        preprocessing_hash="pp1", universe_hash="uh1", dependencies=["adjusted_close"],
    )
    k6 = factor_cache_key(
        factor_id="reversal_20", implementation_hash="abc", parameters={"window": 20},
        window_config={"window_mode": "valid_observations"}, data_version="dv1",
        preprocessing_hash="", universe_hash="uh2", dependencies=["adjusted_close"],
    )
    assert len({k1, k3, k4, k5, k6}) == 5
    store = FactorStore(tmp_path / "artifacts")
    bars = make_bars(60, ("A", "B"))
    panel = compute_factor_panel(bars, "reversal_20", return_diagnostics=True)
    rec = store.save(
        panel, layer="raw", factor_id="reversal_20", implementation_hash="abc",
        parameters={"window": 20}, window_config={"window_mode": "valid_observations"},
        data_version="dv1", start=dt.date(2023, 1, 2), end=dt.date(2023, 12, 31),
        dependencies=["adjusted_close"],
    )
    assert Path(rec["path"]).exists()
    loaded, rec2 = store.load_covering(
        layer="raw", factor_id="reversal_20", implementation_hash="abc",
        parameters={"window": 20}, window_config={"window_mode": "valid_observations"},
        data_version="dv1", start=dt.date(2023, 2, 1), end=dt.date(2023, 6, 30),
        dependencies=["adjusted_close"],
    )
    assert loaded is not None and loaded.height > 0
    assert loaded["date"].min() >= dt.date(2023, 2, 1)
    # different data version misses
    miss, _ = store.load_covering(
        layer="raw", factor_id="reversal_20", implementation_hash="abc",
        parameters={"window": 20}, window_config={"window_mode": "valid_observations"},
        data_version="dv2", start=dt.date(2023, 2, 1), end=dt.date(2023, 6, 30),
        dependencies=["adjusted_close"],
    )
    assert miss is None
    # preprocessed layer is separate
    pp = preprocess_panel(panel)
    store.save(
        pp.frame, layer="preprocessed", factor_id="reversal_20", implementation_hash="abc",
        parameters={"window": 20}, window_config={"window_mode": "valid_observations"},
        data_version="dv1", start=dt.date(2023, 1, 2), end=dt.date(2023, 12, 31),
        preprocessing_hash="pp_x", dependencies=["adjusted_close"],
    )
    status = store.status()
    assert status["entries_by_layer"] == {"raw": 1, "preprocessed": 1}
    # cache invalidate
    removed = store.invalidate(factor_id="reversal_20", layer="raw")
    assert removed == 1
    assert store.status()["entries"] == 1


def test_phase3_valid_observations_matches_legacy_phase2_for_8_factors() -> None:
    bars = make_bars(120, ("A", "B"))
    for fid in ("reversal_5", "reversal_10", "reversal_20", "momentum_20", "momentum_60",
                "volatility_20", "amount_mean_20", "volume_ratio_20"):
        legacy = compute_factor_panel(bars, fid).sort(["symbol", "date"])
        v2 = compute_factor_panel(bars, fid, return_diagnostics=True).sort(["symbol", "date"])
        assert legacy.height == v2.height, fid
        assert legacy["date"].to_list() == v2["date"].to_list(), fid
        assert legacy["symbol"].to_list() == v2["symbol"].to_list(), fid
        assert np.allclose(
            legacy["factor_value"].to_numpy(), v2["factor_value"].to_numpy(), atol=1e-12, equal_nan=True
        ), fid


def test_resolve_definition_scales_lookback_and_min_observations() -> None:
    from quantlab.factors import FactorWindowConfig, resolve_definition
    from quantlab.factors.base import FactorError
    from quantlab.factors.compute_engine import compute_factor_panel_ex

    reg = get_default_registry()
    vol5 = resolve_definition(reg.get("volatility_20"), window=5)
    assert vol5.window == 5 and vol5.lookback == 6 and vol5.min_observations == 5
    bars = make_bars(60, ("A", "B"))
    out = compute_factor_panel_ex(
        bars,
        reg.get("volatility_20"),
        window_config=FactorWindowConfig(window=5),
    )
    assert out.height > 0
    rev60 = resolve_definition(reg.get("reversal_20"), parameters={"window": 60})
    assert rev60.window == 60 and rev60.lookback == 60 and rev60.min_observations == 60
    # explicit min_observations larger than the window is rejected, not crashed deep in Polars
    with pytest.raises(FactorError):
        resolve_definition(reg.get("volatility_20"), window=5, min_observations=10)
    with pytest.raises(FactorError):
        FactorWindowConfig(window=5, min_observations=10)
    with pytest.raises(BacktestError):
        compute_factor_panel(bars, "volatility_20", window=5, min_observations=10, return_diagnostics=True)
