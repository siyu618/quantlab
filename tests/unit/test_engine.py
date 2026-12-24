"""Unit tests for the backtest engine (all data here is synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.engine import (
    commission_for,
    compute_signal_frame,
    max_affordable_lots,
    run_backtest,
)
from quantlab.errors import BacktestError
from tests.helpers import bars_from_closes, bars_with_flat_opens, n_business_days


def _cfg(dates: list[dt.date], **overrides) -> BacktestConfig:
    params = {
        "symbol": "TEST",
        "asset_type": "etf",
        "start_date": dates[0],
        "end_date": dates[-1],
        "ma_window": 20,
        "initial_capital": 100_000.0,
        "commission_rate": 0.0,
        "min_commission": 0.0,
        "stamp_duty_rate": 0.0,
        "slippage_bps": 0.0,
        "lot_size": 100,
        "warmup_calendar_days": 0,
    }
    params.update(overrides)
    return BacktestConfig(**params)


def test_close_signal_is_executed_next_day_open_not_same_close() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 25)
    closes = [10.0] * 19 + [10.5, 10.6, 10.7, 10.8, 10.9, 11.0]
    opens = [10.0] * 19 + [10.4, 10.6, 10.7, 10.8, 10.9, 11.0]
    bars = bars_with_flat_opens(dates, opens, closes)
    config = _cfg(dates, ma_window=20, initial_capital=10_000.0)
    result = run_backtest(bars, dates, config)

    # MA20 becomes valid at index 19 (2024-01-29): close 10.5 > MA 10.025 -> signal 1.
    daily = result.daily
    assert daily["signal"][19] == 1.0
    assert daily["target"][19] == 0.0  # signal produced at close of day 19 is not executed that day
    assert daily["trade"][19] == ""
    assert daily["target"][20] == 1.0  # executed at open of day 20
    assert daily["trade"][20] == "BUY"

    assert result.trades.height == 1
    trade = result.trades.row(0, named=True)
    assert trade["date"] == dates[20]
    assert trade["signal_date"] == dates[19]
    assert trade["side"] == "BUY"
    assert trade["open_price"] == pytest.approx(10.6)
    assert trade["exec_price"] == pytest.approx(10.6)  # zero slippage in this test


def test_signal_on_last_day_is_not_filled() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 21)
    # First 20 bars decline (signal 0), last bar rallies above the MA -> signal 1 only on last day.
    closes = [10.0 - 0.01 * i for i in range(20)] + [10.9]
    opens = [10.0] * 20 + [10.5]
    bars = bars_with_flat_opens(dates, opens, closes)
    result = run_backtest(bars, dates, _cfg(dates, ma_window=20, initial_capital=10_000.0))
    assert result.daily["signal"][-1] == 1.0
    assert result.trades.height == 0
    assert result.daily["shares"].to_list() == [0] * 21


def test_future_data_does_not_affect_past_signals_or_trades() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 60)
    closes: list[float] = []
    p = 10.0
    for i in range(60):
        step = 0.05 if i < 20 else (-0.08 if i < 34 else (0.06 if i < 50 else -0.05))
        p = round(p + step, 4)
        closes.append(p)
    bars = bars_from_closes(dates, closes, open_offset=-0.01)
    cutoff_idx = 40
    full_cfg = _cfg(dates, ma_window=10, initial_capital=50_000.0, commission_rate=0.0003, min_commission=5.0, slippage_bps=2.0)
    trunc_cfg = full_cfg.with_updates(end_date=dates[cutoff_idx])

    full = run_backtest(bars, dates, full_cfg)
    trunc = run_backtest(bars.filter(pl.col("date") <= dates[cutoff_idx]), dates[: cutoff_idx + 1], trunc_cfg)

    cols = [
        "date", "close", "adj_close", "ma", "signal", "target", "shares", "cash",
        "position_value", "nav", "drawdown", "trade", "benchmark_nav",
    ]
    full_past = full.daily.filter(pl.col("date") <= dates[cutoff_idx]).select(cols)
    assert full_past.equals(trunc.daily.select(cols))

    full_trades = full.trades.filter(pl.col("date") <= dates[cutoff_idx]).drop("cash_after", "shares_after")
    trunc_trades = trunc.trades.drop("cash_after", "shares_after")
    assert full_trades.equals(trunc_trades)

    # Directly verify signal computation is prefix-invariant.
    sig_full = compute_signal_frame(bars, ma_window=10)
    sig_trunc = compute_signal_frame(bars.filter(pl.col("date") <= dates[cutoff_idx]), ma_window=10)
    assert sig_full.head(cutoff_idx + 1).select("adj_close", "ma", "signal").equals(
        sig_trunc.select("adj_close", "ma", "signal")
    )


def test_execution_price_commission_stamp_and_cash_math() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 8)
    closes = [10.0, 10.0, 10.0, 10.5, 10.6, 9.5, 9.4, 9.3]
    opens = [10.0, 10.0, 10.0, 10.4, 10.5, 10.0, 9.5, 9.4]
    bars = bars_with_flat_opens(dates, opens, closes)
    config = _cfg(
        dates,
        ma_window=3,
        initial_capital=100_000.0,
        commission_rate=0.001,
        min_commission=5.0,
        stamp_duty_rate=0.0005,
        slippage_bps=10.0,
        lot_size=100,
    )
    result = run_backtest(bars, dates, config)
    assert result.trades.height == 2
    buy = result.trades.row(0, named=True)
    sell = result.trades.row(1, named=True)

    # Buy executed at open of index 4 (10.5), signal from index 3 close.
    assert buy["date"] == dates[4]
    assert buy["signal_date"] == dates[3]
    assert buy["side"] == "BUY"
    assert buy["open_price"] == pytest.approx(10.5)
    assert buy["exec_price"] == pytest.approx(10.5 * 1.001)
    assert buy["shares"] == 9500  # 95 lots: 9500*10.5105 + 99.85 <= 100000
    assert buy["notional"] == pytest.approx(9500 * 10.5105)
    assert buy["commission"] == pytest.approx(99.85)
    assert buy["stamp_duty"] == 0.0
    assert buy["slippage_cost"] == pytest.approx(9500 * 0.0105)
    assert buy["cash_after"] == pytest.approx(100_000.0 - 9500 * 10.5105 - 99.85)
    assert buy["shares_after"] == 9500

    # Sell executed at open of index 6 (9.5), signal from index 5 close.
    assert sell["date"] == dates[6]
    assert sell["signal_date"] == dates[5]
    assert sell["side"] == "SELL"
    assert sell["open_price"] == pytest.approx(9.5)
    assert sell["exec_price"] == pytest.approx(9.5 * 0.999)
    assert sell["shares"] == 9500
    assert sell["notional"] == pytest.approx(9500 * 9.4905)
    assert sell["commission"] == pytest.approx(90.16)
    assert sell["stamp_duty"] == pytest.approx(45.08)
    assert sell["slippage_cost"] == pytest.approx(9500 * 0.0095)
    expected_cash = (100_000.0 - 9500 * 10.5105 - 99.85) + (9500 * 9.4905 - 90.16 - 45.08)
    assert sell["cash_after"] == pytest.approx(expected_cash)
    assert sell["shares_after"] == 0


def test_commission_minimum_and_affordable_lots() -> None:
    assert commission_for(1000.0, 0.0001, 5.0) == 5.0
    assert commission_for(100_000.0, 0.001, 5.0) == 100.0
    assert commission_for(0.0, 0.001, 5.0) == 0.0
    assert max_affordable_lots(1004.0, 10.0, 100, 0.0, 5.0) == 0  # 1000 + 5 > 1004
    assert max_affordable_lots(1005.0, 10.0, 100, 0.0, 5.0) == 1
    assert max_affordable_lots(99.0, 10.0, 100, 0.0, 0.0) == 0


def test_cash_plus_position_reconciles_to_nav_every_day() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 40)
    closes = []
    p = 10.0
    for i in range(40):
        step = 0.06 if i < 12 else (-0.07 if i < 24 else (0.05 if i < 34 else -0.04))
        p = round(p + step, 4)
        closes.append(p)
    bars = bars_from_closes(dates, closes, open_offset=-0.01)
    config = _cfg(
        dates,
        ma_window=5,
        initial_capital=100_000.0,
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_rate=0.0005,
        slippage_bps=2.0,
        lot_size=100,
    )
    result = run_backtest(bars, dates, config)
    assert result.trades.height >= 4  # at least two round trips
    for row in result.daily.to_dicts():
        assert row["nav"] == pytest.approx(row["cash"] + row["shares"] * row["close"], abs=1e-6)
        assert row["position_value"] == pytest.approx(row["shares"] * row["close"], abs=1e-6)
        assert row["cash"] >= -1e-9
        assert row["shares"] >= 0
        assert row["shares"] % config.lot_size == 0
        if row["nav"] > 0:
            assert row["position_weight"] == pytest.approx(row["position_value"] / row["nav"], abs=1e-9)

    # Cash-flow identity: initial - buys + sells (net of fees) + dividends == final cash.
    cash = config.initial_capital
    for t in result.trades.to_dicts():
        if t["side"] == "BUY":
            cash -= t["notional"] + t["commission"]
        else:
            cash += t["notional"] - t["commission"] - t["stamp_duty"]
    cash += sum(result.dividends["net_amount"].to_list()) if result.dividends.height else 0.0
    assert cash == pytest.approx(result.daily["cash"][-1], abs=1e-6)
    assert result.daily["nav"][-1] == pytest.approx(cash + result.trades["shares_after"][-1] * 0 + result.daily["position_value"][-1], abs=1e-6)


def test_dividend_adjusted_signal_and_no_double_counting_in_nav() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 10)
    # Uptrend into the ex-date; on ex-date the raw price drops by the 0.10 dividend,
    # keeping total return flat relative to the prior close (11.20).
    closes = [10.0, 10.2, 10.4, 10.6, 10.8, 11.0, 11.2, 11.1, 11.3, 11.5]
    opens = list(closes)
    bars = bars_with_flat_opens(dates, opens, closes)
    dividends = pl.DataFrame(
        {"ex_date": [dates[7]], "dividend_per_share": [0.10]},
        schema={"ex_date": pl.Date, "dividend_per_share": pl.Float64},
    )
    config = _cfg(dates, ma_window=3, initial_capital=10_000.0, lot_size=100)

    signals_with_div = compute_signal_frame(bars, ma_window=3, dividends=dividends)
    signals_without_div = compute_signal_frame(bars, ma_window=3, dividends=None)
    # Without the dividend adjustment the ex-date raw drop makes close < MA3 -> false exit.
    assert signals_without_div["signal"][7] == 0.0
    # With total-return adjustment the ex-date adj_close equals the prior TR level (11.2)
    # and stays above the MA -> signal remains long.
    assert signals_with_div["adj_close"][7] == pytest.approx(11.2, abs=1e-9)
    assert signals_with_div["adj_close"][6] == pytest.approx(11.2)
    assert signals_with_div["signal"][7] == 1.0

    result = run_backtest(bars, dates, config, dividends=dividends)
    # Entered at index 3 open (after signal at index 2 close) and held through the ex-date.
    assert result.trades.height == 1
    assert result.trades["side"].to_list() == ["BUY"]
    assert result.trades["shares"][0] == 900  # floor(10000 / 10.6 / 100) lots
    daily = result.daily
    shares = int(daily["shares"][7])
    assert shares == 900
    # Dividend credited to shares held at previous close, in cash.
    assert daily["dividend_cash"][7] == pytest.approx(900 * 0.10)
    strat_divs = result.dividends.filter(pl.col("portfolio") == "strategy")
    bench_divs = result.dividends.filter(pl.col("portfolio") == "benchmark")
    assert strat_divs.height == 1
    assert strat_divs["net_amount"][0] == pytest.approx(90.0)
    assert bench_divs.height == 1  # buy-and-hold is long from day 1 and also receives it
    assert daily["benchmark_dividend_cash"][7] == pytest.approx(100.0)  # 1000 shares from day-1 open
    # Total return is flat from day 6 close (11.2) to day 7 close (raw 11.1 + 0.10 cash):
    # NAV must be unchanged. Double counting (adjusted price + cash dividend) would add +90.
    assert daily["nav"][6] == pytest.approx(daily["nav"][7], abs=1e-6)
    assert daily["cash"][7] - daily["cash"][6] == pytest.approx(90.0)
    assert daily["position_value"][7] - daily["position_value"][6] == pytest.approx(-90.0)
    assert daily["dividend_cash"].sum() == pytest.approx(90.0)


def test_dividend_tax_reduces_cash_credit() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 10)
    closes = [10.0, 10.2, 10.4, 10.6, 10.8, 11.0, 11.2, 11.1, 11.3, 11.5]
    bars = bars_with_flat_opens(dates, list(closes), closes)
    dividends = pl.DataFrame(
        {"ex_date": [dates[7]], "dividend_per_share": [0.10]},
        schema={"ex_date": pl.Date, "dividend_per_share": pl.Float64},
    )
    cfg = _cfg(dates, ma_window=3, initial_capital=10_000.0, dividend_tax_rate=0.10)
    res = run_backtest(bars, dates, cfg, dividends=dividends)
    assert res.daily["dividend_cash"][7] == pytest.approx(900 * 0.10 * 0.90)
    assert res.dividends["tax"][0] == pytest.approx(9.0)


def test_benchmark_is_buy_and_hold_with_same_costs_and_dividends() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 12)
    closes = [10.0, 10.1, 10.2, 10.3, 10.4, 10.5, 10.4, 10.5, 10.6, 10.7, 10.8, 10.9]
    opens = [10.05, 10.1, 10.2, 10.3, 10.4, 10.5, 10.5, 10.5, 10.6, 10.7, 10.8, 10.9]
    bars = bars_with_flat_opens(dates, opens, closes)
    dividends = pl.DataFrame(
        {"ex_date": [dates[8]], "dividend_per_share": [0.05]},
        schema={"ex_date": pl.Date, "dividend_per_share": pl.Float64},
    )
    config = _cfg(
        dates, ma_window=3, initial_capital=50_000.0, commission_rate=0.0003,
        min_commission=5.0, slippage_bps=2.0,
    )
    result = run_backtest(bars, dates, config, dividends=dividends)
    assert result.benchmark_trades.height == 1
    b = result.benchmark_trades.row(0, named=True)
    assert b["date"] == dates[0]
    assert b["side"] == "BUY"
    assert b["open_price"] == pytest.approx(10.05)
    assert b["reason"] == "benchmark_entry"
    # Benchmark holds all shares through the end.
    daily = result.daily
    assert daily["benchmark_shares"][-1] == b["shares"]
    assert result.benchmark_metrics["exposure"] == 1.0
    # Both portfolios receive the dividend on 900/.. shares held at previous close.
    assert daily["benchmark_dividend_cash"][8] > 0
    assert result.benchmark_metrics["dividends_received"] > 0
    # Same initial capital and same ending valuation method.
    assert result.benchmark_metrics["final_nav"] == pytest.approx(
        daily["benchmark_cash"][-1] + daily["benchmark_shares"][-1] * closes[-1]
    )


def test_missing_bar_carries_last_close_and_blocks_trading() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 25)
    closes = [10.0] * 19 + [10.5, 10.6, 10.7, 10.9, 11.0, 11.1]
    opens = [10.0] * 19 + [10.6, 10.65, 10.75, 10.9, 11.0, 11.1]
    bars = bars_with_flat_opens(dates, opens, closes)
    gap_day = dates[20]  # signal at index 19 would execute here, but the bar is missing
    bars = bars.filter(pl.col("date") != gap_day)
    result = run_backtest(bars, dates, _cfg(dates, ma_window=20, initial_capital=10_000.0))
    daily = result.daily
    row = daily.filter(pl.col("date") == gap_day).row(0, named=True)
    assert row["has_bar"] is False
    assert row["trade"] == ""
    assert row["shares"] == 0
    assert row["close"] == pytest.approx(10.5)  # carried forward from previous close
    assert row["nav"] == pytest.approx(10_000.0)
    # Trade happens on the next day that actually has a bar.
    assert result.trades.height == 1
    trade = result.trades.row(0, named=True)
    assert trade["date"] == dates[21]
    assert trade["signal_date"] == dates[19]
    assert trade["open_price"] == pytest.approx(10.75)


def test_insufficient_cash_means_no_trade_and_invest_fraction() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 25)
    closes = [10.0] * 19 + [10.5, 10.6, 10.7, 10.8, 10.9, 11.0]
    bars = bars_with_flat_opens(dates, closes, closes)
    tiny = run_backtest(bars, dates, _cfg(dates, ma_window=20, initial_capital=500.0, lot_size=100))
    assert tiny.trades.height == 0
    assert tiny.daily["nav"].to_list() == [500.0] * 25

    half = run_backtest(
        bars, dates, _cfg(dates, ma_window=20, initial_capital=100_000.0, invest_fraction=0.5, lot_size=100)
    )
    assert half.trades.height == 1
    trade = half.trades.row(0, named=True)
    assert trade["notional"] <= 50_000.0 + 1e-9
    assert trade["cash_after"] >= 50_000.0 - 1e-6


def test_engine_is_deterministic() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 50)
    p = 10.0
    closes = []
    for i in range(50):
        p = round(p + (0.05 if i % 20 < 12 else -0.04), 4)
        closes.append(p)
    bars = bars_from_closes(dates, closes, open_offset=-0.01)
    cfg = _cfg(dates, ma_window=8, initial_capital=50_000.0, commission_rate=0.0003, min_commission=5.0)
    r1 = run_backtest(bars, dates, cfg)
    r2 = run_backtest(bars, dates, cfg)
    assert r1.daily.equals(r2.daily)
    assert r1.trades.equals(r2.trades)
    assert r1.metrics == r2.metrics
    assert r1.benchmark_metrics == r2.benchmark_metrics


def test_errors_for_empty_inputs() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 5)
    empty = pl.DataFrame(
        schema={"date": pl.Date, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64}
    )
    with pytest.raises(BacktestError):
        run_backtest(empty, dates, _cfg(dates, ma_window=2))
    bars = bars_with_flat_opens(dates, [10.0] * 5, [10.0] * 5)
    with pytest.raises(BacktestError):
        run_backtest(bars, [], _cfg(dates, ma_window=2))
    # Dividend >= previous close cannot produce a valid adjustment factor.
    bad_div = pl.DataFrame(
        {"ex_date": [dates[2]], "dividend_per_share": [10.0]},
        schema={"ex_date": pl.Date, "dividend_per_share": pl.Float64},
    )
    with pytest.raises(BacktestError):
        compute_signal_frame(bars, ma_window=2, dividends=bad_div)


def test_config_hashing_and_validation() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 5)
    c1 = _cfg(dates, ma_window=20)
    c2 = _cfg(dates, ma_window=20)
    c3 = _cfg(dates, ma_window=21)
    assert c1.config_hash() == c2.config_hash()
    assert c1.config_hash() != c3.config_hash()
    assert BacktestConfig.from_dict(c1.to_dict()) == c1
    with pytest.raises(ValueError):
        _cfg(dates, ma_window=0)
    with pytest.raises(ValueError):
        _cfg(dates, invest_fraction=1.5)
    with pytest.raises(ValueError):
        BacktestConfig(start_date=dt.date(2024, 2, 1), end_date=dt.date(2024, 1, 1))
