"""Daily backtest engine for the 20-day moving-average timing strategy.

Execution and accounting rules (Phase 1):

* **Signal timing**: the moving average is computed on total-return-adjusted
  closes using data up to and including bar *t* (close). The resulting target
  (1 = fully invested, 0 = cash) is only ever executed at the **open of the
  next trading day** with a bar (*t+1*). A signal computed at a close is never
  filled at that same close. Missing signal (fewer than ``ma_window`` bars)
  means target 0 (cash).
* **Prices**: execution and valuation use *unadjusted* raw prices (open/close).
  Adjusted closes are used only for signal computation; adjusted prices are
  never used for cash accounting, so returns are never double counted.
* **Dividends**: on an ex-date, shares held at the previous close receive
  ``shares * dividend_per_share * (1 - dividend_tax_rate)`` in cash. The raw
  price drop on the ex-date plus the cash credit reproduces the total return.
  For ETFs the total-return adjustment factor for the signal is built from the
  same dividend events (``factor *= prev_close / (prev_close - dividend)``),
  for stocks the multiplicative ``hfq_factor`` table is used when provided.
* **Costs**: buy executions pay ``open * (1 + slippage_bps/1e4)``; sells
  receive ``open * (1 - slippage_bps/1e4)``. Commission is
  ``max(min_commission, notional * commission_rate)`` rounded to cents;
  ``stamp_duty_rate`` applies to sells only. Slippage cost is logged
  separately as ``shares * |exec_price - open|`` (already embedded in cash via
  the execution price).
* **Constraints**: long-only, no leverage; buys are rounded down to whole
  ``lot_size`` lots such that notional + commission <= cash * invest_fraction;
  sells close the entire position; no shorting; missing bars (suspension)
  block trading that day and valuation carries forward the last close.
* **Benchmark**: buy and hold with the same initial capital, lot size, costs
  and dividend mechanics; it enters at the first window day's open and holds
  to the end, so the comparison uses the same period and frictions.
"""

from __future__ import annotations

import bisect
import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.metrics import compute_metrics
from quantlab.errors import BacktestError

DAILY_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "has_bar": pl.Boolean,
    "close": pl.Float64,
    "adj_close": pl.Float64,
    "ma": pl.Float64,
    "signal": pl.Float64,
    "target": pl.Float64,
    "shares": pl.Int64,
    "cash": pl.Float64,
    "position_value": pl.Float64,
    "position_weight": pl.Float64,
    "nav": pl.Float64,
    "drawdown": pl.Float64,
    "dividend_cash": pl.Float64,
    "trade": pl.String,
    "benchmark_shares": pl.Int64,
    "benchmark_cash": pl.Float64,
    "benchmark_position_value": pl.Float64,
    "benchmark_position_weight": pl.Float64,
    "benchmark_nav": pl.Float64,
    "benchmark_drawdown": pl.Float64,
    "benchmark_dividend_cash": pl.Float64,
    "benchmark_trade": pl.String,
}

TRADE_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "signal_date": pl.Date,
    "side": pl.String,
    "shares": pl.Int64,
    "open_price": pl.Float64,
    "exec_price": pl.Float64,
    "notional": pl.Float64,
    "commission": pl.Float64,
    "stamp_duty": pl.Float64,
    "slippage_cost": pl.Float64,
    "cash_after": pl.Float64,
    "shares_after": pl.Int64,
    "reason": pl.String,
}

DIVIDEND_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "portfolio": pl.String,
    "shares": pl.Int64,
    "dividend_per_share": pl.Float64,
    "gross_amount": pl.Float64,
    "tax": pl.Float64,
    "net_amount": pl.Float64,
}


@dataclass
class BacktestResult:
    daily: pl.DataFrame
    trades: pl.DataFrame
    benchmark_trades: pl.DataFrame
    dividends: pl.DataFrame
    metrics: dict[str, Any]
    benchmark_metrics: dict[str, Any]
    comparison: dict[str, Any]
    info: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _empty_trades() -> pl.DataFrame:
    return pl.DataFrame(schema=TRADE_SCHEMA)


def _empty_dividends() -> pl.DataFrame:
    return pl.DataFrame(schema=DIVIDEND_SCHEMA)


def commission_for(notional: float, rate: float, min_commission: float) -> float:
    """Commission in CNY rounded to cents (max of minimum and rate * notional)."""
    if notional <= 0:
        return 0.0
    return round(max(min_commission, notional * rate), 2)


def max_affordable_lots(
    budget: float, price: float, lot_size: int, commission_rate: float, min_commission: float
) -> int:
    """Largest number of whole lots whose notional + commission fits ``budget``."""
    if budget <= 0 or price <= 0 or lot_size < 1:
        return 0
    lots = int(budget // (price * lot_size))
    while lots > 0:
        notional = lots * lot_size * price
        comm = commission_for(notional, commission_rate, min_commission)
        if notional + comm <= budget + 1e-9:
            break
        lots -= 1
    return lots


def compute_signal_frame(
    bars: pl.DataFrame,
    *,
    ma_window: int,
    dividends: pl.DataFrame | None = None,
    adj_factors: pl.DataFrame | None = None,
    notes: list[str] | None = None,
) -> pl.DataFrame:
    """Attach adjustment factor, adjusted close, MA and signal to bar rows.

    Only information available at each bar's close is used (rolling window
    looks backward), so future bars never influence earlier signals.
    """
    notes = notes if notes is not None else []
    if bars.height == 0:
        raise BacktestError("no bars supplied to signal computation")
    frame = bars.select("date", "open", "high", "low", "close").drop_nulls("date")
    frame = frame.unique(subset=["date"], keep="last").sort("date")
    if frame.height == 0:
        raise BacktestError("no bars with valid dates supplied to signal computation")

    bar_dates = frame["date"].to_list()
    bar_closes = [float(x) for x in frame["close"].to_list()]

    factors = [1.0] * frame.height
    if adj_factors is not None and adj_factors.height:
        events = adj_factors.drop_nulls(["effective_date", "hfq_factor"]).sort("effective_date")
        ev_dates = events["effective_date"].to_list()
        ev_vals = [float(x) for x in events["hfq_factor"].to_list()]
        for i, d in enumerate(bar_dates):
            pos = bisect.bisect_right(ev_dates, d) - 1
            factors[i] = ev_vals[pos] if pos >= 0 else 1.0
    elif dividends is not None and dividends.height:
        events: list[tuple[dt.date, float]] = []
        for row in dividends.sort("ex_date").to_dicts():
            ex = row.get("ex_date")
            div = row.get("dividend_per_share")
            if ex is None or div is None or float(div) <= 0:
                continue
            pos = bisect.bisect_left(bar_dates, ex) - 1
            if pos < 0:
                notes.append(
                    f"dividend event {ex} ({div}) precedes available bars; "
                    "ignored for signal adjustment (constant scaling does not change MA comparisons)"
                )
                continue
            prev_close = bar_closes[pos]
            if prev_close <= float(div):
                raise BacktestError(
                    f"dividend {div} on {ex} is >= previous close {prev_close}; cannot build adjustment factor"
                )
            events.append((ex, prev_close / (prev_close - float(div))))
        events.sort()
        e_idx = 0
        running = 1.0
        for i, d in enumerate(bar_dates):
            while e_idx < len(events) and events[e_idx][0] <= d:
                running *= events[e_idx][1]
                e_idx += 1
            factors[i] = running

    signal_df = frame.with_columns(pl.Series("factor", factors, dtype=pl.Float64))
    signal_df = signal_df.with_columns((pl.col("close") * pl.col("factor")).alias("adj_close"))
    signal_df = signal_df.with_columns(
        pl.col("adj_close")
        .rolling_mean(window_size=ma_window, min_samples=ma_window)
        .alias("ma")
    )
    signal_df = signal_df.with_columns(
        pl.when(pl.col("ma").is_null())
        .then(pl.lit(None, dtype=pl.Float64))
        .when(pl.col("adj_close") > pl.col("ma"))
        .then(pl.lit(1.0))
        .otherwise(pl.lit(0.0))
        .alias("signal")
    )
    return signal_df


@dataclass
class _Portfolio:
    cash: float
    shares: int = 0
    entered: bool = False


def _execute_buy(
    portfolio: _Portfolio,
    *,
    date: dt.date,
    signal_date: dt.date | None,
    open_price: float,
    config: BacktestConfig,
    reason: str,
) -> dict[str, Any] | None:
    slip = config.slippage_bps / 10_000.0
    exec_price = open_price * (1.0 + slip)
    budget = portfolio.cash * config.invest_fraction
    lots = max_affordable_lots(
        budget,
        exec_price,
        config.lot_size,
        config.commission_rate,
        config.min_commission,
    )
    if lots <= 0:
        return None
    shares = lots * config.lot_size
    notional = shares * exec_price
    commission = commission_for(notional, config.commission_rate, config.min_commission)
    total_cost = notional + commission
    if total_cost > portfolio.cash + 1e-6:
        raise BacktestError(
            f"cash constraint violated on {date}: cost {total_cost} > cash {portfolio.cash}"
        )
    portfolio.cash -= total_cost
    portfolio.shares += shares
    portfolio.entered = True
    return {
        "date": date,
        "signal_date": signal_date,
        "side": "BUY",
        "shares": int(shares),
        "open_price": float(open_price),
        "exec_price": float(exec_price),
        "notional": float(notional),
        "commission": float(commission),
        "stamp_duty": 0.0,
        "slippage_cost": float(shares * (exec_price - open_price)),
        "cash_after": float(portfolio.cash),
        "shares_after": int(portfolio.shares),
        "reason": reason,
    }


def _execute_sell(
    portfolio: _Portfolio,
    *,
    date: dt.date,
    signal_date: dt.date | None,
    open_price: float,
    config: BacktestConfig,
    reason: str,
) -> dict[str, Any] | None:
    if portfolio.shares <= 0:
        return None
    slip = config.slippage_bps / 10_000.0
    exec_price = open_price * (1.0 - slip)
    shares = portfolio.shares
    notional = shares * exec_price
    commission = commission_for(notional, config.commission_rate, config.min_commission)
    stamp = round(notional * config.stamp_duty_rate, 2)
    proceeds = notional - commission - stamp
    portfolio.cash += proceeds
    portfolio.shares = 0
    return {
        "date": date,
        "signal_date": signal_date,
        "side": "SELL",
        "shares": int(shares),
        "open_price": float(open_price),
        "exec_price": float(exec_price),
        "notional": float(notional),
        "commission": float(commission),
        "stamp_duty": float(stamp),
        "slippage_cost": float(shares * (open_price - exec_price)),
        "cash_after": float(portfolio.cash),
        "shares_after": 0,
        "reason": reason,
    }


def _apply_dividend(
    portfolio: _Portfolio,
    *,
    date: dt.date,
    dividend_per_share: float,
    tax_rate: float,
    portfolio_name: str,
    log: list[dict[str, Any]],
) -> float:
    """Credit cash dividends to shares held at the previous close."""
    if portfolio.shares <= 0 or dividend_per_share <= 0:
        return 0.0
    gross = portfolio.shares * dividend_per_share
    tax = gross * tax_rate
    net = gross - tax
    portfolio.cash += net
    log.append(
        {
            "date": date,
            "portfolio": portfolio_name,
            "shares": int(portfolio.shares),
            "dividend_per_share": float(dividend_per_share),
            "gross_amount": float(gross),
            "tax": float(tax),
            "net_amount": float(net),
        }
    )
    return net


def run_backtest(
    bars: pl.DataFrame,
    trade_dates: list[dt.date],
    config: BacktestConfig,
    *,
    dividends: pl.DataFrame | None = None,
    adj_factors: pl.DataFrame | None = None,
) -> BacktestResult:
    """Run the MA timing strategy and a buy-and-hold benchmark."""
    notes: list[str] = []
    if bars.height == 0:
        raise BacktestError("no bars available for the requested symbol/date range")
    bars = bars.drop_nulls("date").unique(subset=["date"], keep="last").sort("date")
    bars = bars.filter(pl.col("date") <= pl.lit(config.end_date, dtype=pl.Date))
    if bars.height == 0:
        raise BacktestError("no bars on or before end_date")

    window = sorted(
        {d for d in trade_dates if config.start_date <= d <= config.end_date}
    )
    if not window:
        raise BacktestError(
            f"no trading dates in backtest window {config.start_date}..{config.end_date}; "
            "check the trading calendar sync"
        )

    if dividends is not None and dividends.height:
        dividends = dividends.filter(
            pl.col("ex_date").is_not_null()
            & (pl.col("ex_date") <= pl.lit(config.end_date, dtype=pl.Date))
        )
    signal_df = compute_signal_frame(
        bars, ma_window=config.ma_window, dividends=dividends, adj_factors=adj_factors, notes=notes
    )

    bar_rows = signal_df.to_dicts()
    bar_dates: list[dt.date] = [r["date"] for r in bar_rows]
    bar_by_date: dict[dt.date, dict[str, Any]] = {r["date"]: r for r in bar_rows}

    dividend_map: dict[dt.date, float] = {}
    if dividends is not None and dividends.height:
        for row in dividends.to_dicts():
            ex = row.get("ex_date")
            val = row.get("dividend_per_share")
            if ex is not None and val is not None and float(val) > 0:
                dividend_map[ex] = dividend_map.get(ex, 0.0) + float(val)

    strategy = _Portfolio(cash=float(config.initial_capital))
    benchmark = _Portfolio(cash=float(config.initial_capital))
    trades: list[dict[str, Any]] = []
    bench_trades: list[dict[str, Any]] = []
    dividend_log: list[dict[str, Any]] = []

    first_idx = bisect.bisect_left(bar_dates, window[0]) - 1
    last_close: float | None = float(bar_rows[first_idx]["close"]) if first_idx >= 0 else None

    daily_rows: list[dict[str, Any]] = []
    strategy_peak = float(config.initial_capital)
    benchmark_peak = float(config.initial_capital)

    for d in window:
        bar = bar_by_date.get(d)
        if bar is not None:
            last_close = float(bar["close"])

        # Summary of the signal as of this day's close (for display).
        idx_today = bisect.bisect_right(bar_dates, d) - 1
        signal_today = None
        ma_today = None
        adj_today = None
        if idx_today >= 0:
            signal_today = bar_rows[idx_today]["signal"]
            ma_today = bar_rows[idx_today]["ma"]
            adj_today = bar_rows[idx_today]["adj_close"]

        # Target to execute at today's open comes strictly from bars before today.
        idx_prev = bisect.bisect_left(bar_dates, d) - 1
        if idx_prev >= 0 and bar_rows[idx_prev]["signal"] is not None:
            target = float(bar_rows[idx_prev]["signal"])
            signal_date: dt.date | None = bar_rows[idx_prev]["date"]
        else:
            target = 0.0
            signal_date = None

        # Dividends: shares held at the previous close receive the distribution.
        div_today = dividend_map.get(d, 0.0)
        strat_div = 0.0
        bench_div = 0.0
        if div_today > 0:
            strat_div = _apply_dividend(
                strategy,
                date=d,
                dividend_per_share=div_today,
                tax_rate=config.dividend_tax_rate,
                portfolio_name="strategy",
                log=dividend_log,
            )
            bench_div = _apply_dividend(
                benchmark,
                date=d,
                dividend_per_share=div_today,
                tax_rate=config.dividend_tax_rate,
                portfolio_name="benchmark",
                log=dividend_log,
            )

        trade_today = ""
        bench_trade_today = ""
        if bar is not None:
            open_price = float(bar["open"])
            if target >= 1.0 and strategy.shares == 0:
                tr = _execute_buy(
                    strategy,
                    date=d,
                    signal_date=signal_date,
                    open_price=open_price,
                    config=config,
                    reason="ma_signal_long",
                )
                if tr is not None:
                    trades.append(tr)
                    trade_today = "BUY"
            elif target <= 0.0 and strategy.shares > 0:
                tr = _execute_sell(
                    strategy,
                    date=d,
                    signal_date=signal_date,
                    open_price=open_price,
                    config=config,
                    reason="ma_signal_flat",
                )
                if tr is not None:
                    trades.append(tr)
                    trade_today = "SELL"
            if not benchmark.entered and benchmark.shares == 0:
                tr_b = _execute_buy(
                    benchmark,
                    date=d,
                    signal_date=None,
                    open_price=open_price,
                    config=config,
                    reason="benchmark_entry",
                )
                if tr_b is not None:
                    bench_trades.append(tr_b)
                    bench_trade_today = "BUY"

        mark = last_close if last_close is not None else 0.0
        strat_pv = strategy.shares * mark
        strat_nav = strategy.cash + strat_pv
        bench_pv = benchmark.shares * mark
        bench_nav = benchmark.cash + bench_pv
        strategy_peak = max(strategy_peak, strat_nav)
        benchmark_peak = max(benchmark_peak, bench_nav)
        daily_rows.append(
            {
                "date": d,
                "has_bar": bar is not None,
                "close": mark,
                "adj_close": adj_today,
                "ma": ma_today,
                "signal": signal_today,
                "target": target,
                "shares": int(strategy.shares),
                "cash": float(strategy.cash),
                "position_value": float(strat_pv),
                "position_weight": float(strat_pv / strat_nav) if strat_nav > 0 else 0.0,
                "nav": float(strat_nav),
                "drawdown": float(strat_nav / strategy_peak - 1.0) if strategy_peak > 0 else 0.0,
                "dividend_cash": float(strat_div),
                "trade": trade_today,
                "benchmark_shares": int(benchmark.shares),
                "benchmark_cash": float(benchmark.cash),
                "benchmark_position_value": float(bench_pv),
                "benchmark_position_weight": float(bench_pv / bench_nav) if bench_nav > 0 else 0.0,
                "benchmark_nav": float(bench_nav),
                "benchmark_drawdown": float(bench_nav / benchmark_peak - 1.0)
                if benchmark_peak > 0
                else 0.0,
                "benchmark_dividend_cash": float(bench_div),
                "benchmark_trade": bench_trade_today,
            }
        )

    daily = pl.DataFrame(daily_rows, schema=DAILY_SCHEMA)
    trades_df = pl.DataFrame(trades, schema=TRADE_SCHEMA) if trades else _empty_trades()
    bench_df = pl.DataFrame(bench_trades, schema=TRADE_SCHEMA) if bench_trades else _empty_trades()
    dividends_df = (
        pl.DataFrame(dividend_log, schema=DIVIDEND_SCHEMA) if dividend_log else _empty_dividends()
    )

    metrics = compute_metrics(
        daily,
        trades_df,
        initial_capital=config.initial_capital,
        risk_free_rate=config.risk_free_rate,
    )
    benchmark_metrics = compute_metrics(
        daily,
        bench_df,
        nav_col="benchmark_nav",
        shares_col="benchmark_shares",
        dividend_col="benchmark_dividend_cash",
        drawdown_col="benchmark_drawdown",
        initial_capital=config.initial_capital,
        risk_free_rate=config.risk_free_rate,
    )
    comparison = {
        "cumulative_return_excess": round(
            metrics["cumulative_return"] - benchmark_metrics["cumulative_return"], 10
        ),
        "annualized_return_excess": round(
            metrics["annualized_return"] - benchmark_metrics["annualized_return"], 10
        ),
        "max_drawdown_difference": round(
            metrics["max_drawdown"] - benchmark_metrics["max_drawdown"], 10
        ),
        "final_nav_ratio": round(
            metrics["final_nav"] / benchmark_metrics["final_nav"], 10
        )
        if benchmark_metrics["final_nav"]
        else None,
        "final_nav_excess": round(metrics["final_nav"] - benchmark_metrics["final_nav"], 10),
    }
    info = {
        "symbol": config.symbol,
        "asset_type": config.asset_type,
        "window_start": str(window[0]),
        "window_end": str(window[-1]),
        "window_trading_days": len(window),
        "bars_loaded": signal_df.height,
        "bars_first_date": str(signal_df["date"].min()),
        "bars_last_date": str(signal_df["date"].max()),
        "warmup_bars_before_window": sum(1 for d in bar_dates if d < window[0]),
        "ma_window": config.ma_window,
        "first_signal_date": next(
            (str(r["date"]) for r in bar_rows if r["signal"] is not None), None
        ),
        "execution": "next_open_after_close_signal",
        "price_basis": "raw_prices_with_cash_dividends",
        "signal_price_basis": "total_return_adjusted_close",
        "dividend_events_in_window": sorted(str(d) for d in dividend_map if window[0] <= d <= window[-1]),
    }
    return BacktestResult(
        daily=daily,
        trades=trades_df,
        benchmark_trades=bench_df,
        dividends=dividends_df,
        metrics=metrics,
        benchmark_metrics=benchmark_metrics,
        comparison=comparison,
        info=info,
        notes=notes,
    )
