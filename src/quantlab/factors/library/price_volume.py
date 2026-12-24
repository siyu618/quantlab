"""Price-volume relationship factors and single-bar price decomposition."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    return [
        make_def(
            "price_volume_corr_20",
            display_name="20日价量相关性",
            description="Rolling Pearson correlation between adjusted close and volume over 20 observations.",
            category="price_volume",
            formula="corr(adj_close, volume, window=20)",
            kind="rolling_corr_pv",
            required_fields=["adjusted_close", "volume"],
            window=20,
            min_observations=20,
            direction="higher_is_better",
            hypothesis="量价齐升常被解读为资金认可趋势；量价背离可能预示趋势衰竭。",
            dependency=["adjusted_close", "volume"],
        ),
        make_def(
            "return_volume_corr_20",
            display_name="20日收益-成交量相关性",
            description="Rolling Pearson correlation between daily returns and volume over 20 observations.",
            category="price_volume",
            formula="corr(r_t, volume_t, window=20)",
            kind="rolling_corr_rv",
            required_fields=["adjusted_close", "volume"],
            window=20,
            lookback=21,
            min_observations=20,
            direction="higher_is_better",
            hypothesis="收益与成交量同向变化反映追涨杀跌情绪与资金推动。",
            dependency=["adjusted_close", "volume"],
        ),
        make_def(
            "price_amount_corr_20",
            display_name="20日价额相关性",
            description="Rolling Pearson correlation between adjusted close and turnover amount over 20 observations.",
            category="price_volume",
            formula="corr(adj_close, amount, window=20)",
            kind="rolling_corr_pa",
            required_fields=["adjusted_close", "amount"],
            window=20,
            min_observations=20,
            direction="higher_is_better",
            hypothesis="成交额加权后的量价关系对大盘股与小盘股更可比。",
            dependency=["adjusted_close", "amount"],
        ),
        make_def(
            "close_location_value",
            display_name="收盘位置值(CLV)",
            description=(
                "Close location within the day's high-low range: "
                "((close - low) - (high - close)) / (high - low), in [-1, 1]; null if high == low."
            ),
            category="price_volume",
            formula="((close_t - low_t) - (high_t - close_t)) / (high_t - low_t)",
            kind="close_location_value",
            required_fields=["high", "low", "close"],
            window=1,
            min_observations=1,
            direction="higher_is_better",
            hypothesis="收盘靠近日内高点表示买盘强势，可能延续至次日。",
            dependency=["high", "low", "close"],
        ),
        make_def(
            "overnight_return",
            display_name="隔夜收益",
            description="Overnight gap return: adj_open_t / adj_close_(t-1) - 1.",
            category="price_volume",
            formula="adj_open_t / adj_close_(t-1) - 1",
            kind="overnight_return",
            required_fields=["open", "adjusted_close"],
            window=1,
            lookback=1,
            min_observations=1,
            direction="higher_is_better",
            hypothesis="隔夜信息释放与情绪冲击可能带来短期延续或反转。",
            dependency=["open", "adjusted_close"],
        ),
        make_def(
            "intraday_return",
            display_name="日内收益",
            description="Open-to-close return: close_t / open_t - 1 (scale-invariant, raw or adjusted).",
            category="price_volume",
            formula="close_t / open_t - 1",
            kind="intraday_return",
            required_fields=["open", "close"],
            window=1,
            min_observations=1,
            direction="higher_is_better",
            hypothesis="日内买卖力量对比反映当日信息消化方向。",
            dependency=["open", "close"],
        ),
    ]
