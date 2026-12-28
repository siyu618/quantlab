"""Phase 4 benchmark system & audit tests (synthetic TEST DATA only)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from quantlab.agent import benchmark as bm
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.helpers import seed_portfolio_synthetic_store


@pytest.fixture
def synthetic_store(settings: Settings) -> tuple[DataStore, dt.date, dt.date]:
    store = DataStore(settings)
    store.init()
    seeded = seed_portfolio_synthetic_store(store)
    provider = seeded["provider"]
    assert seeded["summary"]["status"] == "succeeded"
    return store, provider.start, provider.end_date


def test_independent_theoretical_ew_on_synthetic_data(synthetic_store):
    store, start, end = synthetic_store
    res = bm.independent_theoretical_ew(store, start, end, min_listing_days=0)
    assert res["benchmark_id"] == "theoretical_equal_weight"
    assert res["return_type"] == "total_return_portfolio"
    assert len(res["dates"]) == len(res["nav"])
    assert len(res["dates"]) > 100
    assert res["metrics"]["n_days"] == len(res["dates"])
    assert res["metrics"]["final_nav"] > 0
    assert res["metrics"]["annualized_volatility"] is not None
    assert res["metrics"]["n_rebalances"] >= 10
    # synthetic prices are deterministic waves near 1.0; returns should be modest
    assert abs(res["metrics"]["cumulative_return"]) < 1.0


def test_theoretical_ew_cross_validation_pass_and_fail(synthetic_store):
    store, start, end = synthetic_store
    ind = bm.independent_theoretical_ew(store, start, end, min_listing_days=0)
    nav = ind["nav"] * 1_000_000.0
    dates = ind["dates"]
    # identical engine series -> PASS
    daily = pl.DataFrame({"date": dates, "nav": nav, "benchmark_ew_nav": nav})
    cv = bm.cross_validate_ew(ind, daily, engine_initial_capital=1_000_000.0)
    assert cv["status"] == "PASS" and cv["cumulative_return_diff"] == pytest.approx(0.0, abs=1e-12)
    # distorted engine series -> FAIL
    bad = nav * 1.5
    daily_bad = pl.DataFrame({"date": dates, "nav": nav, "benchmark_ew_nav": bad})
    cv_bad = bm.cross_validate_ew(ind, daily_bad, engine_initial_capital=1_000_000.0)
    assert cv_bad["status"] == "FAIL"
    # missing column -> INCONCLUSIVE
    assert bm.cross_validate_ew(ind, pl.DataFrame({"date": dates, "nav": nav}))["status"] == "INCONCLUSIVE"


def _daily_frame(start: dt.date, n: int, daily_ret: float, *, cash: float | None = None, n_pos: float | None = None) -> pl.DataFrame:
    dates = [start + dt.timedelta(days=i) for i in range(n)]
    nav = 1_000_000.0 * np.cumprod(np.full(n, 1.0 + daily_ret))
    data = {"date": dates, "nav": nav}
    if cash is not None:
        data["cash_weight"] = np.full(n, cash)
    if n_pos is not None:
        data["n_positions"] = np.full(n, n_pos)
    return pl.DataFrame(data)


def test_audit_flags_cash_constrained_equal_weight_anomaly():
    start = dt.date(2016, 1, 4)
    # legacy A3/A4-like series: 98% cash, tiny vol, tiny return
    daily = _daily_frame(start, 2500, 0.0000016, cash=0.979, n_pos=88)
    res = bm.audit_benchmark_series(
        name="A3_EW_universe_gross", daily=daily, role="equal_weight_universe_benchmark",
        expected_fully_invested=True, market_vol=0.246,
        benchmark_start=daily["date"].min(), benchmark_end=daily["date"].max(),
        benchmark_label="equal_weight",
    )
    assert res["overall_status"] == "FAIL"
    for c in ("cash_ratio", "abnormal_low_volatility", "target_vs_actual_weight_gap", "capital_utilization", "benchmark_definition_consistency"):
        assert c in res["failed_checks"]
    assert res["thresholds"]["cash_ratio"]["fail"] == 0.30


def test_audit_passes_healthy_fully_invested_strategy():
    start = dt.date(2016, 1, 4)
    rng = np.random.default_rng(0)
    n = 2500
    dates = [start + dt.timedelta(days=i) for i in range(n)]
    rets = rng.normal(0.0002, 0.015, n)
    nav = 1_000_000.0 * np.cumprod(1.0 + rets)
    daily = pl.DataFrame({
        "date": dates, "nav": nav, "cash_weight": np.full(n, 0.01),
        "n_positions": np.full(n, 30), "position_weight": np.full(n, 0.99),
    })
    res = bm.audit_benchmark_series(
        name="strategy_ok", daily=daily, role="strategy", expected_fully_invested=True,
        market_vol=0.25, benchmark_start=dates[0], benchmark_end=dates[-1],
    )
    assert res["overall_status"] == "PASS", res["failed_checks"]
    assert res["failed_checks"] == []


def test_audit_date_alignment_and_return_convention_checks():
    start = dt.date(2016, 1, 4)
    daily = _daily_frame(start, 100, 0.0005, cash=0.01, n_pos=30)
    r = bm.audit_benchmark_series(
        name="csi500_total_return", daily=daily, role="price_index_benchmark", expected_fully_invested=True,
        market_vol=0.2, benchmark_start=dt.date(2016, 2, 1), benchmark_end=dt.date(2025, 12, 31),
        benchmark_label="csi500 total return",
    )
    assert "same_period_comparison" in r["failed_checks"]
    assert "date_alignment" in r["failed_checks"]
    assert any(c["check"] == "return_convention" and c["status"] == "FAIL" for c in r["checks"])
    # too few days warning/fail
    r_short = bm.audit_benchmark_series(
        name="short", daily=_daily_frame(start, 3, 0.001, cash=0.01, n_pos=30),
        role="strategy", expected_fully_invested=True, market_vol=0.2,
    )
    assert "sufficient_history" in r_short["failed_checks"]


def test_phase35_correction_artifacts_exist_and_old_preserved():
    """Real-artifact check skipped when artifacts absent (CI/offline); asserts preserved paths."""
    from pathlib import Path

    art = Path("/Users/zhiyutian/quantlab/artifacts")
    old_a3 = art / "experiments" / "phase3_5" / "matrix" / "runs" / "A3_EW_universe_gross.json"
    new = art / "experiments" / "phase3_5_benchmark_v2" / "benchmark_correction_v2.json"
    if not old_a3.exists() or not new.exists():
        pytest.skip("real warehouse artifacts unavailable in this environment")
    import json

    old = json.loads(old_a3.read_text(encoding="utf-8"))
    import math

    assert math.isclose(old["metrics"]["cumulative_return"], 0.0400379052, rel_tol=1e-6)
    corr = json.loads(new.read_text(encoding="utf-8"))
    assert corr["legacy_A3_definition_audit"]["avg_cash_weight"] > 0.9
    assert corr["legacy_A4_definition_audit"]["avg_cash_weight"] > 0.9
    assert corr["theoretical_ew_cross_validation"]["status"] == "PASS"
    assert corr["legacy_A3_definition_audit"]["audit"]["overall_status"] == "FAIL"
    assert corr["legacy_A4_definition_audit"]["audit"]["overall_status"] == "FAIL"
