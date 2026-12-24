"""Performance metrics for a daily NAV series and trade log.

Conventions (documented in docs and the HTML report):

* ``cumulative_return`` = final NAV / initial capital - 1.
* ``annualized_return`` = (final NAV / initial capital) ** (252 / n_days) - 1,
  where ``n_days`` is the number of trading days in the backtest window.
* Returns are computed against the initial capital for day 1 and then
  day-over-day close-to-close NAV changes (including dividends, costs and
  slippage).
* ``sharpe`` = (mean daily return * 252 - risk_free_rate) / (std daily return * sqrt(252)),
  sample standard deviation (ddof=1); 0.0 when volatility is zero.
* ``max_drawdown`` = minimum of NAV / running-peak NAV - 1, seeded with the
  initial capital as the first peak.
* ``turnover`` = total traded notional / average NAV over the window;
  ``turnover_annualized`` scales by 252 / n_days.
"""

from __future__ import annotations

import math
from typing import Any

import polars as pl

TRADING_DAYS_PER_YEAR = 252


def compute_metrics(
    daily: pl.DataFrame,
    trades: pl.DataFrame,
    *,
    nav_col: str = "nav",
    shares_col: str = "shares",
    dividend_col: str = "dividend_cash",
    drawdown_col: str = "drawdown",
    initial_capital: float,
    risk_free_rate: float = 0.0,
) -> dict[str, Any]:
    navs = [float(x) for x in daily[nav_col].to_list()]
    n_days = len(navs)
    if n_days == 0:
        return {
            "final_nav": initial_capital,
            "cumulative_return": 0.0,
            "annualized_return": 0.0,
            "annualized_volatility": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "turnover": 0.0,
            "turnover_annualized": 0.0,
            "trade_count": 0,
            "buy_count": 0,
            "sell_count": 0,
            "total_commission": 0.0,
            "total_stamp_duty": 0.0,
            "total_slippage_cost": 0.0,
            "total_fees": 0.0,
            "dividends_received": 0.0,
            "exposure": 0.0,
            "n_days": 0,
        }

    returns: list[float] = []
    prev = initial_capital
    for v in navs:
        returns.append(v / prev - 1.0 if prev != 0 else 0.0)
        prev = v

    final_nav = navs[-1]
    growth = final_nav / initial_capital
    cumulative_return = growth - 1.0
    annualized_return = growth ** (TRADING_DAYS_PER_YEAR / n_days) - 1.0 if growth > 0 else -1.0

    mean_ret = sum(returns) / n_days
    if n_days > 1:
        var = sum((r - mean_ret) ** 2 for r in returns) / (n_days - 1)
        std = math.sqrt(var)
    else:
        std = 0.0
    annualized_volatility = std * math.sqrt(TRADING_DAYS_PER_YEAR)
    sharpe = (
        (mean_ret * TRADING_DAYS_PER_YEAR - risk_free_rate) / annualized_volatility
        if annualized_volatility > 0
        else 0.0
    )

    max_drawdown = min(float(x) for x in daily[drawdown_col].to_list())

    total_notional = float(trades["notional"].sum()) if trades.height else 0.0
    avg_nav = sum(navs) / n_days
    turnover = total_notional / avg_nav if avg_nav > 0 else 0.0
    turnover_annualized = turnover * TRADING_DAYS_PER_YEAR / n_days

    if trades.height:
        sides = trades["side"].to_list()
        buy_count = sum(1 for s in sides if s == "BUY")
        sell_count = sum(1 for s in sides if s == "SELL")
        total_commission = float(trades["commission"].sum())
        total_stamp = float(trades["stamp_duty"].sum())
        total_slippage = float(trades["slippage_cost"].sum())
    else:
        buy_count = sell_count = 0
        total_commission = total_stamp = total_slippage = 0.0

    shares_series = daily[shares_col].to_list()
    exposure = sum(1 for s in shares_series if s and s > 0) / n_days
    dividends_received = float(daily[dividend_col].sum())

    def r10(x: float) -> float:
        return round(float(x), 10)

    return {
        "final_nav": r10(final_nav),
        "cumulative_return": r10(cumulative_return),
        "annualized_return": r10(annualized_return),
        "annualized_volatility": r10(annualized_volatility),
        "sharpe": r10(sharpe),
        "max_drawdown": r10(max_drawdown),
        "turnover": r10(turnover),
        "turnover_annualized": r10(turnover_annualized),
        "trade_count": int(trades.height),
        "buy_count": int(buy_count),
        "sell_count": int(sell_count),
        "total_commission": r10(total_commission),
        "total_stamp_duty": r10(total_stamp),
        "total_slippage_cost": r10(total_slippage),
        "total_fees": r10(total_commission + total_stamp),
        "dividends_received": r10(dividends_received),
        "exposure": r10(exposure),
        "n_days": int(n_days),
    }
