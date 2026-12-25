"""Extended liquidity and trading-risk factors (Phase 3.2)."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (10, 120):
        defs.append(
            make_def(
                f"amount_mean_{w}",
                display_name=f"{w}日平均成交额",
                description=(
                    f"Mean daily turnover amount (CNY, unadjusted) over {w} observations. "
                    "Liquidity / size proxy."
                ),
                category="liquidity",
                formula=f"mean(amount, window={w})",
                kind="amount_mean",
                required_fields=["amount"],
                window=w,
                min_observations=w,
                direction="higher_is_better",
                hypothesis="成交额是流动性与规模的代理变量；窗口越长越稳定但越滞后。",
                dependency=["amount"],
            )
        )
    defs.extend(
        [
            make_def(
                "amount_median_20",
                display_name="20日成交额中位数",
                description=(
                    "Rolling median daily turnover amount (CNY) over 20 observations. More robust "
                    "to one-day volume spikes than the mean."
                ),
                category="liquidity",
                formula="median(amount, window=20)",
                kind="amount_median",
                required_fields=["amount"],
                window=20,
                min_observations=20,
                direction="higher_is_better",
                hypothesis="中位数成交额可避免单日异常放量把低流动性股票误判为高流动性。",
                dependency=["amount"],
            ),
            make_def(
                "turnover_mean_20",
                display_name="20日平均换手率",
                description=(
                    "Mean daily turnover rate (percent, source stock_bars turnover_rate_pct) over "
                    "20 observations. Unit: %."
                ),
                category="liquidity",
                formula="mean(turnover_rate_pct, window=20)",
                kind="turnover_mean",
                required_fields=["turnover_rate_pct"],
                window=20,
                min_observations=20,
                direction="higher_is_better",
                hypothesis="换手率是剔除股本规模后的相对流动性度量；换手率低可能反映关注度不足或锁定筹码。",
                dependency=["stock_bars.turnover_rate_pct"],
                notes="Missing turnover yields null (never imputed).",
            ),
            make_def(
                "turnover_mean_60",
                display_name="60日平均换手率",
                description="Mean daily turnover rate (percent) over 60 observations.",
                category="liquidity",
                formula="mean(turnover_rate_pct, window=60)",
                kind="turnover_mean",
                required_fields=["turnover_rate_pct"],
                window=60,
                min_observations=60,
                direction="higher_is_better",
                hypothesis="较长窗口换手率刻画中期流动性状态，较少受短期事件影响。",
                dependency=["stock_bars.turnover_rate_pct"],
            ),
            make_def(
                "volume_mean_20",
                display_name="20日平均成交量",
                description="Mean daily volume (shares) over 20 observations.",
                category="liquidity",
                formula="mean(volume, window=20)",
                kind="volume_mean",
                required_fields=["volume"],
                window=20,
                min_observations=20,
                direction="higher_is_better",
                hypothesis="成交量（股数）与成交额互补：低价股的成交股数可能很大但金额很小。",
                dependency=["volume"],
            ),
            make_def(
                "amihud_60",
                display_name="60日Amihud非流动性",
                description=(
                    "Amihud illiquidity over 60 observations: mean(|daily return| / amount) * 1e9 "
                    "(price impact per CNY traded). Higher = more illiquid."
                ),
                category="liquidity",
                formula="mean(|r_t| / amount_t, window=60) * 1e9",
                kind="amihud",
                required_fields=["adjusted_close", "amount"],
                window=60,
                lookback=61,
                min_observations=60,
                direction="lower_is_better",
                hypothesis="中期 Amihud 非流动性比20日更稳定，可区分持续低流动性与暂时成交萎缩。",
                dependency=["adjusted_close", "amount"],
            ),
            make_def(
                "amount_volatility_20",
                display_name="20日成交额波动率",
                description=(
                    "Coefficient of variation of daily turnover amount over 20 observations: "
                    "std(amount, ddof=1) / mean(amount)."
                ),
                category="liquidity",
                formula="rolling_std(amount, 20, ddof=1) / rolling_mean(amount, 20)",
                kind="amount_volatility",
                required_fields=["amount"],
                window=20,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="成交额剧烈波动意味着流动性不稳定，实际成交与冲击成本不确定性更高。",
                dependency=["amount"],
            ),
            make_def(
                "suspension_days_60",
                display_name="60日停牌/缺失天数",
                description=(
                    "Number of exchange trading days in the trailing 60 trading-day calendar "
                    "window with no valid bar (missing/suspended; calendar-based, requires "
                    "trading calendar)."
                ),
                category="risk",
                formula="sum(1[no valid bar], window=60 trading days)",
                kind="suspension_days",
                required_fields=["_calendar_presence"],
                window=60,
                min_observations=60,
                direction="lower_is_better",
                hypothesis="停牌/缺失无法交易，长期停牌还隐含信息与退市风险。",
                dependency=["trade_calendar", "stock_bars"],
                notes="Calendar-presence proxy; BaoStock suspension_history is used for validation.",
            ),
            make_def(
                "suspension_days_250",
                display_name="250日停牌/缺失天数",
                description="Number of missing/suspended trading days in the trailing 250 trading-day calendar window.",
                category="risk",
                formula="sum(1[no valid bar], window=250 trading days)",
                kind="suspension_days",
                required_fields=["_calendar_presence"],
                window=250,
                min_observations=250,
                direction="lower_is_better",
                hypothesis="年度停牌天数刻画长期可交易性风险。",
                dependency=["trade_calendar", "stock_bars"],
            ),
            make_def(
                "days_since_resume",
                display_name="距最近复牌天数",
                description=(
                    "Trading days since the last missing/suspended day ended within a 250-day "
                    "window (0 = first trading day after resumption; capped at 250 when no gap "
                    "occurs in the window)."
                ),
                category="risk",
                formula="min(days since last missing bar ended, 250)",
                kind="days_since_resume",
                required_fields=["_calendar_presence"],
                window=250,
                min_observations=250,
                direction="higher_is_better",
                hypothesis="刚复牌的股票常伴随补跌/补涨与异常波动，需要单独识别。",
                dependency=["trade_calendar", "stock_bars"],
            ),
            make_def(
                "recent_missing_ratio",
                display_name="近20日缺失比例",
                description=(
                    "Fraction of the trailing 20 trading days with no valid bar "
                    "(missing/suspended), in [0, 1]."
                ),
                category="risk",
                formula="mean(1[no valid bar], window=20 trading days)",
                kind="recent_missing_ratio",
                required_fields=["_calendar_presence"],
                window=20,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="近期频繁缺 bar 的股票无法可靠成交，流动性风险高。",
                dependency=["trade_calendar", "stock_bars"],
            ),
            make_def(
                "listing_age",
                display_name="上市年龄(交易日)",
                description=(
                    "Trading days since listing date (0 on the first trading day; requires "
                    "reference list_date and trading calendar)."
                ),
                category="risk",
                formula="trading_days_between(list_date, date)",
                kind="listing_age",
                required_fields=["list_date"],
                window=1,
                min_observations=1,
                lookback=1,
                direction="higher_is_better",
                hypothesis="新上市股票的定价与交易行为更不稳定，次新股效应与锁定期解禁风险需要控制。",
                dependency=["stock_list.list_date", "trade_calendar"],
            ),
        ]
    )
    return defs
