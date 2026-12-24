"""Performance analytics: NAV/risk metrics, trade quality, benchmark-relative metrics.

Formulas (documented in docs/BACKTEST_ENGINE.md and every report):

* Daily returns: first day vs initial capital (or period base), then day-over-day
  NAV changes including dividends, costs and slippage.
* Annualization factor: 252 trading days.
* Annualized return: ``(final_nav / base) ** (252 / n_days) - 1``.
* Volatility: sample std (ddof=1) of daily returns x sqrt(252).
* Sharpe: ``(mean_daily_return * 252 - rf) / (std_daily * sqrt(252))``.
* Sortino: ``(mean_daily_return * 252 - rf) / (sqrt(mean(min(r - rf/252, 0)^2)) * sqrt(252))``
  (downside deviation over all days).
* Max drawdown: minimum of NAV / running peak - 1, peak seeded with the base.
* Calmar: annualized return / abs(max drawdown).
* Max drawdown duration: trading-day count from the peak before the max-drawdown
  trough to the first recovery to that peak (or to the end if not recovered);
  recovery days = trough to recovery (None if never recovered).
* Tracking error: std(strategy daily return - benchmark daily return, ddof=1) x sqrt(252).
* Information ratio: annualized mean daily excess return / tracking error.
* Beta: cov(strategy, benchmark) / var(benchmark), ddof=1.
* Alpha: ``(mean_s - rf/252 - beta * (mean_b - rf/252)) * 252`` (annualized).
* Turnover: total traded notional / average NAV; annualized x 252 / n_days.
* Trade success rate / average holding period: FIFO matching of sells to buy
  lots; holding period in calendar days; open positions marked to the final date.
  Buy cost per share includes buy commission/transfer fee; sell proceeds per
  share are net of sell commission/stamp/transfer; a matched lot is a success
  when net sell proceeds > buy cost.
* Cost ratio: total costs (commission + stamp + transfer + slippage) / average
  NAV, and total costs / total traded notional.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import OrderedDict, deque
from typing import Any

import polars as pl

TRADING_DAYS_PER_YEAR = 252


def _r10(x: float | None) -> float | None:
    if x is None:
        return None
    return round(float(x), 10)


def _nav_series_stats(
    dates: list[dt.date | None],
    navs: list[float | None],
    drawdowns: list[float | None],
    *,
    initial_capital: float,
    risk_free_rate: float,
) -> dict[str, Any]:
    valid_pairs = [
        (d, float(v), dd)
        for d, v, dd in zip(dates, navs, drawdowns, strict=True)
        if v is not None
    ]
    n_days = len(navs)
    n_valid = len(valid_pairs)
    if n_valid == 0:
        return {
            "final_nav": None,
            "cumulative_return": None,
            "annualized_return": None,
            "annualized_volatility": None,
            "sharpe": None,
            "sortino": None,
            "calmar": None,
            "max_drawdown": None,
            "max_drawdown_duration_days": None,
            "max_drawdown_recovery_days": None,
            "max_drawdown_peak_date": None,
            "max_drawdown_trough_date": None,
            "max_drawdown_recovery_date": None,
            "daily_win_rate": None,
            "n_days": int(n_days),
        }
    valid_navs = [v for _, v, _ in valid_pairs]
    returns: list[float] = []
    prev = initial_capital
    for v in valid_navs:
        returns.append(v / prev - 1.0 if prev != 0 else 0.0)
        prev = v
    final_nav = valid_navs[-1]
    growth = final_nav / initial_capital if initial_capital > 0 else 0.0
    cumulative_return = growth - 1.0
    annualized_return = (
        growth ** (TRADING_DAYS_PER_YEAR / n_valid) - 1.0 if growth > 0 else -1.0
    )
    mean_ret = sum(returns) / n_valid
    if n_valid > 1:
        var = sum((r - mean_ret) ** 2 for r in returns) / (n_valid - 1)
        std = math.sqrt(var)
    else:
        std = 0.0
    annualized_volatility = std * math.sqrt(TRADING_DAYS_PER_YEAR)
    rf_daily = risk_free_rate / TRADING_DAYS_PER_YEAR
    sharpe = (
        (mean_ret * TRADING_DAYS_PER_YEAR - risk_free_rate) / annualized_volatility
        if annualized_volatility > 0
        else 0.0
    )
    downside_var = sum(min(r - rf_daily, 0.0) ** 2 for r in returns) / n_valid
    downside_dev = math.sqrt(downside_var) * math.sqrt(TRADING_DAYS_PER_YEAR)
    sortino = (
        (mean_ret * TRADING_DAYS_PER_YEAR - risk_free_rate) / downside_dev
        if downside_dev > 0
        else 0.0
    )
    dd_vals = [float(x) for x in drawdowns if x is not None]
    max_drawdown = min(dd_vals) if dd_vals else 0.0
    calmar = (
        annualized_return / abs(max_drawdown)
        if max_drawdown < 0
        else 0.0
    )
    # Drawdown duration / recovery using valid pairs in chronological order.
    peak_idx = 0
    trough_idx = -1
    max_dd_seen = 0.0
    running_peak_val = initial_capital
    running_peak_idx = 0
    for i, v in enumerate(valid_navs):
        if v > running_peak_val:
            running_peak_val = v
            running_peak_idx = i
        dd = v / running_peak_val - 1.0 if running_peak_val > 0 else 0.0
        if dd < max_dd_seen:
            max_dd_seen = dd
            peak_idx = running_peak_idx
            trough_idx = i
    if trough_idx >= 0:
        recovery_idx: int | None = None
        peak_nav = valid_navs[peak_idx]
        for j in range(trough_idx + 1, n_valid):
            if valid_navs[j] >= peak_nav:
                recovery_idx = j
                break
        end_idx = recovery_idx if recovery_idx is not None else n_valid - 1
        dd_duration = end_idx - peak_idx
        recovery_days = (recovery_idx - trough_idx) if recovery_idx is not None else None
        peak_date = str(valid_pairs[peak_idx][0]) if valid_pairs[peak_idx][0] else None
        trough_date = str(valid_pairs[trough_idx][0]) if valid_pairs[trough_idx][0] else None
        recovery_date = (
            str(valid_pairs[recovery_idx][0])
            if recovery_idx is not None and valid_pairs[recovery_idx][0]
            else None
        )
    else:
        dd_duration = 0
        recovery_days = None
        peak_date = trough_date = recovery_date = None
    daily_win_rate = sum(1 for r in returns if r > 0) / n_valid
    return {
        "final_nav": _r10(final_nav),
        "cumulative_return": _r10(cumulative_return),
        "annualized_return": _r10(annualized_return),
        "annualized_volatility": _r10(annualized_volatility),
        "sharpe": _r10(sharpe),
        "sortino": _r10(sortino),
        "calmar": _r10(calmar),
        "max_drawdown": _r10(max_drawdown),
        "max_drawdown_duration_days": int(dd_duration),
        "max_drawdown_recovery_days": int(recovery_days) if recovery_days is not None else None,
        "max_drawdown_peak_date": peak_date,
        "max_drawdown_trough_date": trough_date,
        "max_drawdown_recovery_date": recovery_date,
        "daily_win_rate": _r10(daily_win_rate),
        "n_days": int(n_days),
    }


def compute_monthly_returns(
    dates: list[dt.date | None],
    navs: list[float | None],
    *,
    initial_capital: float,
) -> dict[str, float | None]:
    """Calendar-month returns from month-end NAV (first month vs base)."""
    rows = [
        (d, float(v))
        for d, v in zip(dates, navs, strict=True)
        if d is not None and v is not None
    ]
    if not rows:
        return {}
    month_last: dict[str, float] = {}
    for d, v in rows:
        month_last[f"{d.year:04d}-{d.month:02d}"] = v
    out: dict[str, float | None] = OrderedDict()
    prev = float(initial_capital)
    for key in sorted(month_last):
        v = month_last[key]
        out[key] = _r10(v / prev - 1.0) if prev > 0 else None
        prev = v
    return out


def compute_yearly_returns(
    daily: pl.DataFrame,
    *,
    columns: dict[str, str],
    initial_capital: float,
) -> dict[str, dict[str, float | None]]:
    if daily.height == 0:
        return {}
    dates = daily["date"].to_list()
    years = sorted({d.year for d in dates if d is not None})
    out: dict[str, dict[str, float | None]] = {}
    for name, col in columns.items():
        navs = daily[col].to_list()
        series: dict[str, float | None] = {}
        prev = float(initial_capital)
        for y in years:
            vals = [
                float(v)
                for d, v in zip(dates, navs, strict=True)
                if d is not None and d.year == y and v is not None
            ]
            if not vals:
                series[str(y)] = None
                continue
            last = vals[-1]
            series[str(y)] = _r10(last / prev - 1.0) if prev > 0 else None
            prev = last
        out[name] = OrderedDict(sorted(series.items()))
    return out


def _trade_quality(
    trades: pl.DataFrame | None,
    positions: pl.DataFrame | None,
    end_date: dt.date | None,
) -> dict[str, Any]:
    if trades is None or trades.height == 0:
        return {
            "avg_holding_period_days": None,
            "trade_success_rate": None,
            "fifo_matched_shares": 0,
            "fifo_closed_pnl": 0.0,
        }
    rows = trades.sort(["date", "symbol", "side"]).to_dicts()
    queues: dict[str, deque[list[Any]]] = {}
    matched_shares = 0.0
    closed_shares = 0.0
    hold_days_sum = 0.0
    pnl_sum = 0.0
    wins = 0.0
    for r in rows:
        sym = str(r["symbol"])
        shares = float(r["shares"])
        q = queues.setdefault(sym, deque())
        transfer = float(r.get("transfer_fee") or 0.0)
        commission = float(r.get("commission") or 0.0)
        stamp = float(r.get("stamp_duty") or 0.0)
        notional = float(r["notional"])
        if r["side"] == "BUY":
            unit_cost = (notional + commission + transfer) / shares if shares > 0 else 0.0
            q.append([shares, r["date"], unit_cost])
        else:
            sell_net_ps = (notional - commission - stamp - transfer) / shares if shares > 0 else 0.0
            remaining = shares
            while remaining > 1e-9 and q:
                lot = q[0]
                take = min(remaining, lot[0])
                buy_date = lot[1]
                hold_days = (
                    (r["date"] - buy_date).days
                    if isinstance(r["date"], dt.date) and isinstance(buy_date, dt.date)
                    else 0
                )
                pnl = (sell_net_ps - lot[2]) * take
                hold_days_sum += hold_days * take
                matched_shares += take
                closed_shares += take
                pnl_sum += pnl
                wins += take if pnl > 0 else 0.0
                lot[0] -= take
                remaining -= take
                if lot[0] <= 1e-9:
                    q.popleft()
    # Open positions (if provided) held from buy date to end date
    if positions is not None and positions.height and end_date is not None:
        last_by_symbol = (
            positions.sort(["date", "symbol"]).group_by("symbol").last()
        )
        for r in last_by_symbol.to_dicts():
            sym = str(r["symbol"])
            open_shares = float(r["shares"])
            remaining = open_shares
            q = queues.get(sym)
            if not q or remaining <= 0:
                continue
            while remaining > 1e-9 and q:
                lot = q[0]
                take = min(remaining, lot[0])
                buy_date = lot[1]
                hold_days = (
                    (end_date - buy_date).days if isinstance(buy_date, dt.date) else 0
                )
                hold_days_sum += hold_days * take
                matched_shares += take
                lot[0] -= take
                remaining -= take
                if lot[0] <= 1e-9:
                    q.popleft()
    return {
        "avg_holding_period_days": _r10(hold_days_sum / matched_shares)
        if matched_shares > 0
        else None,
        "trade_success_rate": _r10(wins / closed_shares) if closed_shares > 0 else None,
        "fifo_matched_shares": int(round(matched_shares)),
        "fifo_closed_pnl": _r10(pnl_sum),
    }


def compare_returns(
    strategy_daily: pl.DataFrame,
    benchmark_col: str,
    *,
    nav_col: str = "nav",
    risk_free_rate: float = 0.0,
) -> dict[str, Any]:
    """Benchmark-relative metrics using aligned daily NAV returns."""
    if benchmark_col not in strategy_daily.columns:
        return {}
    dates = strategy_daily["date"].to_list()
    s_nav = strategy_daily[nav_col].to_list()
    b_nav = strategy_daily[benchmark_col].to_list()
    s_rets: list[float] = []
    b_rets: list[float] = []
    prev_s = None
    prev_b = None
    for _d, s, b in zip(dates, s_nav, b_nav, strict=True):
        if s is None or b is None:
            continue
        s_f, b_f = float(s), float(b)
        if prev_s is not None and prev_b is not None and prev_s > 0 and prev_b > 0:
            s_rets.append(s_f / prev_s - 1.0)
            b_rets.append(b_f / prev_b - 1.0)
        prev_s, prev_b = s_f, b_f
    n = len(s_rets)
    if n < 2:
        return {
            "annualized_excess_return": None,
            "tracking_error": None,
            "information_ratio": None,
            "alpha": None,
            "beta": None,
            "correlation": None,
        }
    mean_s = sum(s_rets) / n
    mean_b = sum(b_rets) / n
    diffs = [a - b for a, b in zip(s_rets, b_rets, strict=True)]
    mean_d = sum(diffs) / n
    var_d = sum((x - mean_d) ** 2 for x in diffs) / (n - 1)
    te = math.sqrt(var_d) * math.sqrt(TRADING_DAYS_PER_YEAR)
    ann_excess = mean_d * TRADING_DAYS_PER_YEAR
    ir = ann_excess / te if te > 0 else 0.0
    var_b = sum((x - mean_b) ** 2 for x in b_rets) / (n - 1)
    cov = sum(
        (a - mean_s) * (b - mean_b) for a, b in zip(s_rets, b_rets, strict=True)
    ) / (n - 1)
    beta = cov / var_b if var_b > 0 else 0.0
    rf_daily = risk_free_rate / TRADING_DAYS_PER_YEAR
    alpha = (mean_s - rf_daily - beta * (mean_b - rf_daily)) * TRADING_DAYS_PER_YEAR
    std_s = math.sqrt(sum((x - mean_s) ** 2 for x in s_rets) / (n - 1))
    std_b = math.sqrt(var_b)
    corr = cov / (std_s * std_b) if std_s > 0 and std_b > 0 else 0.0
    return {
        "annualized_excess_return": _r10(ann_excess),
        "tracking_error": _r10(te),
        "information_ratio": _r10(ir),
        "alpha": _r10(alpha),
        "beta": _r10(beta),
        "correlation": _r10(corr),
    }


def compute_portfolio_metrics(
    daily: pl.DataFrame,
    trades: pl.DataFrame | None,
    *,
    nav_col: str = "nav",
    drawdown_col: str = "drawdown",
    dividend_col: str | None = "dividend_cash",
    exposure_series: list[bool] | None = None,
    initial_capital: float,
    risk_free_rate: float = 0.0,
    with_trades: bool = True,
    orders: pl.DataFrame | None = None,
    positions: pl.DataFrame | None = None,
    end_date: dt.date | None = None,
) -> dict[str, Any]:
    dates = daily["date"].to_list() if "date" in daily.columns else [None] * daily.height
    navs = [None if v is None else float(v) for v in daily[nav_col].to_list()]
    dds = [None if v is None else float(v) for v in daily[drawdown_col].to_list()]
    stats = _nav_series_stats(
        dates, navs, dds, initial_capital=initial_capital, risk_free_rate=risk_free_rate
    )
    monthly = compute_monthly_returns(dates, navs, initial_capital=initial_capital)
    valid_navs = [v for v in navs if v is not None]
    n_days = len(navs)
    n_valid = len(valid_navs)
    avg_nav = sum(valid_navs) / n_valid if n_valid else 0.0
    monthly_vals = [v for v in monthly.values() if v is not None]
    monthly_win_rate = (
        sum(1 for v in monthly_vals if v > 0) / len(monthly_vals) if monthly_vals else 0.0
    )
    if with_trades and trades is not None and trades.height:
        total_notional = float(trades["notional"].sum())
        buy_count = int((trades["side"] == "BUY").sum())
        sell_count = int((trades["side"] == "SELL").sum())
        total_commission = float(trades["commission"].sum())
        total_stamp = float(trades["stamp_duty"].sum())
        total_transfer = (
            float(trades["transfer_fee"].sum()) if "transfer_fee" in trades.columns else 0.0
        )
        total_slippage = float(trades["slippage_cost"].sum())
        trade_count = int(trades.height)
        quality = _trade_quality(trades, positions, end_date)
    else:
        total_notional = 0.0
        buy_count = sell_count = trade_count = 0
        total_commission = total_stamp = total_transfer = total_slippage = 0.0
        quality = {
            "avg_holding_period_days": None,
            "trade_success_rate": None,
            "fifo_matched_shares": 0,
            "fifo_closed_pnl": 0.0,
        }
    turnover = total_notional / avg_nav if avg_nav > 0 else 0.0
    turnover_annualized = turnover * TRADING_DAYS_PER_YEAR / n_valid if n_valid else 0.0
    dividends_received = (
        float(daily[dividend_col].sum())
        if dividend_col and dividend_col in daily.columns
        else 0.0
    )
    if exposure_series is not None and n_days:
        exposure = sum(1 for x in exposure_series if x) / n_days
    else:
        exposure = 0.0
    total_fees = total_commission + total_stamp + total_transfer
    total_costs = total_fees + total_slippage
    order_count = int(orders.height) if orders is not None else 0
    rejected_count = (
        int(orders.filter(pl.col("status") == "REJECTED").height)
        if orders is not None and orders.height
        else 0
    )
    rejection_rate = rejected_count / order_count if order_count > 0 else 0.0
    cost_ratio_nav = total_costs / avg_nav if avg_nav > 0 else 0.0
    cost_ratio_turnover = total_costs / total_notional if total_notional > 0 else 0.0
    return {
        **stats,
        "monthly_win_rate": _r10(monthly_win_rate),
        "monthly_returns": monthly,
        "turnover": _r10(turnover),
        "turnover_annualized": _r10(turnover_annualized),
        "trade_count": int(trade_count),
        "buy_count": int(buy_count),
        "sell_count": int(sell_count),
        "order_count": int(order_count),
        "rejected_order_count": int(rejected_count),
        "order_rejection_rate": _r10(rejection_rate),
        "total_traded_notional": _r10(total_notional),
        "total_commission": _r10(total_commission),
        "total_stamp_duty": _r10(total_stamp),
        "total_transfer_fee": _r10(total_transfer),
        "total_slippage_cost": _r10(total_slippage),
        "total_fees": _r10(total_fees),
        "total_costs": _r10(total_costs),
        "total_cost_ratio_of_avg_nav": _r10(cost_ratio_nav),
        "total_cost_ratio_of_traded_notional": _r10(cost_ratio_turnover),
        "dividends_received": _r10(dividends_received),
        "exposure": _r10(exposure),
        "avg_holding_period_days": quality["avg_holding_period_days"],
        "trade_success_rate": quality["trade_success_rate"],
        "fifo_matched_shares": quality["fifo_matched_shares"],
        "fifo_closed_pnl": quality["fifo_closed_pnl"],
    }


def comparison_metrics(
    strategy: dict[str, Any], benchmark: dict[str, Any]
) -> dict[str, Any]:
    def _sub(a: Any, b: Any) -> float | None:
        if a is None or b is None:
            return None
        return _r10(float(a) - float(b))

    def _ratio(a: Any, b: Any) -> float | None:
        if a is None or b is None or not b:
            return None
        return _r10(float(a) / float(b))

    return {
        "cumulative_return_excess": _sub(
            strategy.get("cumulative_return"), benchmark.get("cumulative_return")
        ),
        "annualized_return_excess": _sub(
            strategy.get("annualized_return"), benchmark.get("annualized_return")
        ),
        "max_drawdown_difference": _sub(
            strategy.get("max_drawdown"), benchmark.get("max_drawdown")
        ),
        "sharpe_difference": _sub(strategy.get("sharpe"), benchmark.get("sharpe")),
        "final_nav_ratio": _ratio(strategy.get("final_nav"), benchmark.get("final_nav")),
        "final_nav_excess": _sub(strategy.get("final_nav"), benchmark.get("final_nav")),
    }


def _recompute_drawdown(values: list[float | None], base: float) -> list[float | None]:
    out: list[float | None] = []
    peak = base
    for v in values:
        if v is None:
            out.append(None)
            continue
        peak = max(peak, float(v))
        out.append(float(v) / peak - 1.0 if peak > 0 else 0.0)
    return out


def compute_period_metrics(
    daily: pl.DataFrame,
    trades: pl.DataFrame | None,
    *,
    start: dt.date,
    end: dt.date,
    columns: dict[str, str],
    initial_capital: float,
    risk_free_rate: float = 0.0,
    orders: pl.DataFrame | None = None,
    positions: pl.DataFrame | None = None,
) -> dict[str, Any]:
    """Metrics restricted to [start, end] with base NAV from the prior day."""
    sub = daily.filter((pl.col("date") >= start) & (pl.col("date") <= end))
    if sub.height == 0:
        return {"window": {"start": str(start), "end": str(end), "trading_days": 0}}
    cutoff = daily.filter(pl.col("date") < start)
    base: dict[str, float] = {}
    for name, col in columns.items():
        base_val = float(initial_capital)
        if cutoff.height:
            prev_vals = [v for v in cutoff[col].to_list() if v is not None]
            if prev_vals:
                base_val = float(prev_vals[-1])
        base[name] = base_val
    sub_trades = (
        trades.filter((pl.col("date") >= start) & (pl.col("date") <= end))
        if trades is not None and trades.height and "date" in trades.columns
        else None
    )
    sub_orders = (
        orders.filter((pl.col("date") >= start) & (pl.col("date") <= end))
        if orders is not None and orders.height and "date" in orders.columns
        else None
    )
    sub_positions = (
        positions.filter((pl.col("date") >= start) & (pl.col("date") <= end))
        if positions is not None and positions.height and "date" in positions.columns
        else None
    )
    out: dict[str, Any] = {
        "window": {
            "start": str(start),
            "end": str(end),
            "trading_days": sub.height,
            "base_nav": {k: _r10(v) for k, v in base.items()},
        }
    }
    work = sub
    for name, col in columns.items():
        work = work.with_columns(
            pl.Series(f"__dd_{name}", _recompute_drawdown(work[col].to_list(), base[name]))
        )
    for name, col in columns.items():
        is_strategy = name == "strategy"
        exposure = None
        if is_strategy and "n_positions" in sub.columns:
            exposure = [int(n) > 0 for n in sub["n_positions"].to_list()]
        elif name == "equal_weight" and "benchmark_ew_position_value" in sub.columns:
            exposure = [
                v is not None and float(v) > 0
                for v in sub["benchmark_ew_position_value"].to_list()
            ]
        elif name == "index":
            exposure = [v is not None for v in sub[col].to_list()]
        out[name] = compute_portfolio_metrics(
            work,
            sub_trades if is_strategy else None,
            nav_col=col,
            drawdown_col=f"__dd_{name}",
            dividend_col=(
                "dividend_cash"
                if is_strategy
                else ("benchmark_ew_dividend_cash" if name == "equal_weight" else None)
            ),
            exposure_series=exposure,
            initial_capital=base[name],
            risk_free_rate=risk_free_rate,
            with_trades=is_strategy,
            orders=sub_orders if is_strategy else None,
            positions=sub_positions if is_strategy else None,
            end_date=end,
        )
    if "strategy" in out and "equal_weight" in out:
        out["comparison_equal_weight"] = comparison_metrics(out["strategy"], out["equal_weight"])
        out["relative_equal_weight"] = compare_returns(
            sub, "benchmark_ew_nav", nav_col="nav", risk_free_rate=risk_free_rate
        )
    if "strategy" in out and "index" in out and columns.get("index"):
        out["comparison_index"] = comparison_metrics(out["strategy"], out["index"])
        out["relative_index"] = compare_returns(
            sub, columns["index"], nav_col=columns.get("strategy", "nav"), risk_free_rate=risk_free_rate
        )
    return out


class PerformanceAnalyzer:
    """Stateless façade over performance metric functions."""

    def __init__(self, *, initial_capital: float, risk_free_rate: float = 0.0) -> None:
        self.initial_capital = float(initial_capital)
        self.risk_free_rate = float(risk_free_rate)

    def metrics(self, daily: pl.DataFrame, trades: pl.DataFrame | None, **kwargs: Any) -> dict[str, Any]:
        return compute_portfolio_metrics(
            daily,
            trades,
            initial_capital=self.initial_capital,
            risk_free_rate=self.risk_free_rate,
            **kwargs,
        )

    def yearly(self, daily: pl.DataFrame, columns: dict[str, str]) -> dict[str, Any]:
        return compute_yearly_returns(
            daily, columns=columns, initial_capital=self.initial_capital
        )

    def period(self, daily: pl.DataFrame, trades: pl.DataFrame | None, *, start: dt.date, end: dt.date, columns: dict[str, str], **kwargs: Any) -> dict[str, Any]:
        return compute_period_metrics(
            daily,
            trades,
            start=start,
            end=end,
            columns=columns,
            initial_capital=self.initial_capital,
            risk_free_rate=self.risk_free_rate,
            **kwargs,
        )
