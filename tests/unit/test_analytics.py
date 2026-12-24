"""Performance analytics tests with hand-computed expectations (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import math

import polars as pl
import pytest

from quantlab.analytics import (
    compare_returns,
    comparison_metrics,
    compute_monthly_returns,
    compute_period_metrics,
    compute_portfolio_metrics,
    compute_yearly_returns,
)
from tests.helpers import n_business_days


def _daily_from_navs(dates: list[dt.date], navs: list[float], initial: float) -> pl.DataFrame:
    peak = initial
    dd = []
    for v in navs:
        peak = max(peak, v)
        dd.append(v / peak - 1.0)
    return pl.DataFrame(
        {
            "date": dates,
            "nav": navs,
            "drawdown": dd,
            "n_positions": [1] * len(dates),
            "dividend_cash": [0.0] * len(dates),
        }
    )


def test_nav_metrics_hand_computed_sortino_calmar_drawdown_duration() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 6)
    # base 100 -> 110 (peak), 99 (dd), 104.5, 110 (recovery), 121, 121
    navs = [110.0, 99.0, 104.5, 110.0, 121.0, 121.0]
    daily = _daily_from_navs(dates, navs, 100.0)
    m = compute_portfolio_metrics(
        daily, None, initial_capital=100.0, risk_free_rate=0.0, with_trades=False,
        exposure_series=[True] * 6,
    )
    rets = []
    prev = 100.0
    for v in navs:
        rets.append(v / prev - 1.0)
        prev = v
    mean = sum(rets) / 6
    var = sum((r - mean) ** 2 for r in rets) / 5
    std = math.sqrt(var)
    assert m["cumulative_return"] == pytest.approx(0.21)
    assert m["annualized_return"] == pytest.approx(1.21 ** (252 / 6) - 1)
    assert m["annualized_volatility"] == pytest.approx(std * math.sqrt(252))
    assert m["sharpe"] == pytest.approx(mean * 252 / (std * math.sqrt(252)))
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in rets) / 6) * math.sqrt(252)
    assert m["sortino"] == pytest.approx(mean * 252 / downside)
    assert m["max_drawdown"] == pytest.approx(99.0 / 110.0 - 1.0)
    assert m["max_drawdown_duration_days"] == 3  # peak idx0 -> recovery idx3
    assert m["max_drawdown_recovery_days"] == 2  # trough idx1 -> recovery idx3
    assert m["max_drawdown_peak_date"] == str(dates[0])
    assert m["max_drawdown_trough_date"] == str(dates[1])
    assert m["max_drawdown_recovery_date"] == str(dates[3])
    assert m["calmar"] == pytest.approx(m["annualized_return"] / abs(m["max_drawdown"]))
    assert m["daily_win_rate"] == pytest.approx(sum(1 for r in rets if r > 0) / 6)


def test_monthly_yearly_returns_and_trades_quality() -> None:
    dates = [
        dt.date(2023, 12, 29),
        dt.date(2024, 1, 31),
        dt.date(2024, 2, 29),
        dt.date(2024, 12, 31),
        dt.date(2025, 1, 31),
    ]
    navs = [100.0, 110.0, 99.0, 130.0, 140.0]
    monthly = compute_monthly_returns(dates, navs, initial_capital=100.0)
    assert monthly["2024-01"] == pytest.approx(0.10)
    assert monthly["2024-02"] == pytest.approx(99.0 / 110.0 - 1.0)
    assert monthly["2024-12"] == pytest.approx(130.0 / 99.0 - 1.0)
    assert monthly["2025-01"] == pytest.approx(140.0 / 130.0 - 1.0)
    daily = pl.DataFrame(
        {"date": dates, "nav": navs, "drawdown": [0.0] * 5, "n_positions": [1] * 5, "dividend_cash": [0.0] * 5}
    )
    yearly = compute_yearly_returns(
        daily, columns={"strategy": "nav"}, initial_capital=100.0
    )
    assert yearly["strategy"]["2024"] == pytest.approx(0.30)
    assert yearly["strategy"]["2025"] == pytest.approx(140.0 / 130.0 - 1.0)

    trades = pl.DataFrame(
        {
            "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 12), dt.date(2024, 1, 20)],
            "symbol": ["A", "A", "A"],
            "side": ["BUY", "SELL", "BUY"],
            "shares": [100, 100, 100],
            "notional": [1000.0, 1200.0, 1200.0],
            "commission": [5.0, 5.0, 5.0],
            "stamp_duty": [0.0, 1.0, 0.0],
            "transfer_fee": [0.0, 0.0, 0.0],
            "slippage_cost": [0.0, 0.0, 0.0],
        }
    )
    positions = pl.DataFrame(
        {"date": [dt.date(2024, 1, 20)], "symbol": ["A"], "shares": [100]}
    )
    daily2 = _daily_from_navs([dt.date(2024, 1, 2), dt.date(2024, 1, 12), dt.date(2024, 1, 20)], [1000.0, 1200.0, 1200.0], 1000.0)
    m = compute_portfolio_metrics(
        daily2,
        trades,
        initial_capital=1000.0,
        orders=None,
        positions=positions,
        end_date=dt.date(2024, 1, 20),
    )
    # Buy cost/share = (1000+5)/100 = 10.05; sell net/share = (1200-5-1)/100 = 11.94
    # Closed lot holding days = 10, PnL/share = 1.89 > 0 -> success 1.0
    # Open lot held from Jan 20 to end Jan 20 = 0 days; avg holding = (10*100 + 0*100)/200 = 5
    assert m["avg_holding_period_days"] == pytest.approx(5.0)
    assert m["trade_success_rate"] == pytest.approx(1.0)
    assert m["fifo_closed_pnl"] == pytest.approx(189.0)
    assert m["total_fees"] == pytest.approx(16.0)
    assert m["total_costs"] == pytest.approx(16.0)
    assert m["turnover"] == pytest.approx(3400.0 / ((1000 + 1200 + 1200) / 3))


def test_benchmark_relative_metrics() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 5)
    s_nav = [100.0, 102.0, 101.0, 105.0, 110.0]
    b_nav = [100.0, 101.0, 101.5, 103.0, 104.0]
    daily = pl.DataFrame(
        {
            "date": dates,
            "nav": s_nav,
            "benchmark": b_nav,
            "drawdown": [0.0] * 5,
            "n_positions": [1] * 5,
            "dividend_cash": [0.0] * 5,
            "benchmark_ew_nav": b_nav,
        }
    )
    rel = compare_returns(daily, "benchmark_ew_nav", nav_col="nav")
    sr = [s_nav[i] / s_nav[i - 1] - 1 for i in range(1, 5)]
    br = [b_nav[i] / b_nav[i - 1] - 1 for i in range(1, 5)]
    n = 4
    mean_s = sum(sr) / n
    mean_b = sum(br) / n
    var_b = sum((x - mean_b) ** 2 for x in br) / (n - 1)
    cov = sum((a - mean_s) * (b - mean_b) for a, b in zip(sr, br, strict=True)) / (n - 1)
    beta = cov / var_b
    alpha = (mean_s - beta * mean_b) * 252
    diffs = [a - b for a, b in zip(sr, br, strict=True)]
    te = math.sqrt(sum((d - sum(diffs) / n) ** 2 for d in diffs) / (n - 1)) * math.sqrt(252)
    ir = (sum(diffs) / n) * 252 / te
    assert rel["beta"] == pytest.approx(beta, abs=1e-8)
    assert rel["alpha"] == pytest.approx(alpha, abs=1e-8)
    assert rel["tracking_error"] == pytest.approx(te, abs=1e-8)
    assert rel["information_ratio"] == pytest.approx(ir, abs=1e-8)
    assert rel["annualized_excess_return"] == pytest.approx((mean_s - mean_b) * 252, abs=1e-8)


def test_period_metrics_use_prior_nav_as_base() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 6)
    navs = [100.0, 110.0, 120.0, 90.0, 95.0, 100.0]
    daily = _daily_from_navs(dates, navs, 100.0)
    daily = daily.with_columns(pl.col("nav").alias("benchmark_ew_nav")).with_columns(
        [pl.col("drawdown").alias("benchmark_ew_drawdown"), pl.lit(0.0).alias("benchmark_ew_dividend_cash"), pl.lit(1.0).alias("benchmark_ew_position_value")]
    )
    res = compute_period_metrics(
        daily, None, start=dates[2], end=dates[4], columns={"strategy": "nav", "equal_weight": "benchmark_ew_nav"}, initial_capital=100.0,
    )
    # Period starts at dates[2]; prior nav = dates[1] = 110; end dates[4] = 95 -> cumulative 95/110 - 1
    assert res["strategy"]["cumulative_return"] == pytest.approx(95.0 / 110.0 - 1.0)
    assert res["equal_weight"]["cumulative_return"] == pytest.approx(95.0 / 110.0 - 1.0)
    assert res["window"]["trading_days"] == 3
    assert "comparison_equal_weight" in res
    cmp = comparison_metrics(res["strategy"], res["equal_weight"])
    assert cmp["cumulative_return_excess"] == pytest.approx(0.0)
