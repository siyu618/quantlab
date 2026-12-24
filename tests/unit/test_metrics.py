"""Unit tests for metrics computation (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import math
import statistics

import polars as pl
import pytest

from quantlab.backtest.metrics import compute_metrics


def _daily(navs: list[float], shares: list[int], dividends: list[float] | None = None) -> pl.DataFrame:
    n = len(navs)
    dividends = dividends or [0.0] * n
    peak = 100.0
    dds = []
    for v in navs:
        peak = max(peak, v)
        dds.append(v / peak - 1.0)
    return pl.DataFrame(
        {
            "date": [dt.date(2024, 1, 2) + dt.timedelta(days=i) for i in range(n)],
            "nav": navs,
            "shares": shares,
            "dividend_cash": dividends,
            "drawdown": dds,
            "position_value": [s * 1.0 for s in shares],
        }
    )


def test_core_metrics_hand_computed() -> None:
    navs = [100.0, 110.0, 99.0, 105.0]
    daily = _daily(navs, [100, 100, 100, 100])
    trades = pl.DataFrame(
        {"side": ["BUY"], "notional": [1000.0], "commission": [3.0], "stamp_duty": [0.0], "slippage_cost": [1.0]}
    )
    m = compute_metrics(daily, trades, initial_capital=100.0, risk_free_rate=0.0)

    assert m["final_nav"] == pytest.approx(105.0)
    assert m["cumulative_return"] == pytest.approx(0.05)
    assert m["annualized_return"] == pytest.approx((105.0 / 100.0) ** (252 / 4) - 1.0, rel=1e-9)
    returns = [100.0 / 100.0 - 1, 110.0 / 100.0 - 1, 99.0 / 110.0 - 1, 105.0 / 99.0 - 1]
    mean = sum(returns) / 4
    std = statistics.stdev(returns)
    assert m["annualized_volatility"] == pytest.approx(std * math.sqrt(252), rel=1e-9)
    assert m["sharpe"] == pytest.approx(mean * 252 / (std * math.sqrt(252)), rel=1e-9)
    assert m["max_drawdown"] == pytest.approx(99.0 / 110.0 - 1.0)
    assert m["n_days"] == 4
    assert m["exposure"] == 1.0
    assert m["trade_count"] == 1
    assert m["buy_count"] == 1
    assert m["sell_count"] == 0
    assert m["total_commission"] == pytest.approx(3.0)
    assert m["total_fees"] == pytest.approx(3.0)
    avg_nav = sum(navs) / 4
    assert m["turnover"] == pytest.approx(1000.0 / avg_nav)
    assert m["turnover_annualized"] == pytest.approx(1000.0 / avg_nav * 252 / 4)


def test_drawdown_seeded_with_initial_capital() -> None:
    daily = _daily([95.0, 100.0], [0, 0])
    m = compute_metrics(daily, pl.DataFrame(schema={"side": pl.String, "notional": pl.Float64, "commission": pl.Float64, "stamp_duty": pl.Float64, "slippage_cost": pl.Float64}), initial_capital=100.0)
    assert m["max_drawdown"] == pytest.approx(-0.05)
    assert m["exposure"] == 0.0
    assert m["cumulative_return"] == pytest.approx(0.0)


def test_zero_volatility_sharpe_is_zero_and_dividends_counted() -> None:
    daily = _daily([100.0, 100.0, 100.0], [0, 0, 0], dividends=[0.0, 5.0, 0.0])
    # With flat NAV but a dividend, return series is all zeros only if nav stays 100.
    m = compute_metrics(
        daily,
        pl.DataFrame(schema={"side": pl.String, "notional": pl.Float64, "commission": pl.Float64, "stamp_duty": pl.Float64, "slippage_cost": pl.Float64}),
        initial_capital=100.0,
    )
    assert m["annualized_volatility"] == 0.0
    assert m["sharpe"] == 0.0
    assert m["dividends_received"] == pytest.approx(5.0)
    assert m["max_drawdown"] == 0.0


def test_empty_daily_returns_neutral_metrics() -> None:
    empty_daily = pl.DataFrame(
        schema={"nav": pl.Float64, "shares": pl.Int64, "dividend_cash": pl.Float64, "drawdown": pl.Float64}
    )
    empty_trades = pl.DataFrame(schema={"side": pl.String, "notional": pl.Float64, "commission": pl.Float64})
    m = compute_metrics(empty_daily, empty_trades, initial_capital=1000.0)
    assert m["final_nav"] == pytest.approx(1000.0)
    assert m["cumulative_return"] == 0.0
    assert m["n_days"] == 0
