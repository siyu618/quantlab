"""Technical indicator factors."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (5, 20, 60):
        defs.append(
            make_def(
                f"ma_bias_{w}",
                display_name=f"{w}日均线乖离率",
                description=(
                    f"Adjusted close deviation from its {w}-observation moving average: "
                    f"adj_close_t / mean(adj_close, {w}) - 1."
                ),
                category="technical",
                formula=f"adj_close_t / rolling_mean(adj_close, {w}) - 1",
                kind="ma_bias",
                required_fields=["adjusted_close"],
                window=w,
                direction="higher_is_better",
                hypothesis="价格偏离均线过远可能引发均值回归；乖离率衡量短期超买超卖。",
                dependency=["adjusted_close"],
            )
        )
    defs.extend(
        [
            make_def(
                "bollinger_position_20",
                display_name="20日布林带位置",
                description=(
                    "Position in Bollinger bands in standard-deviation units: "
                    "(adj_close - MA20) / (2 * rolling_std(adj_close, 20, ddof=1)); "
                    "0 at the middle band, +-1 at the bands."
                ),
                category="technical",
                formula="(adj_close_t - MA20) / (2 * std20)",
                kind="bollinger_position",
                required_fields=["adjusted_close"],
                window=20,
                min_observations=20,
                direction="higher_is_better",
                hypothesis="价格相对波动区间的位置刻画超买超卖状态，可能预测短期反转。",
                dependency=["adjusted_close"],
            ),
            make_def(
                "rsi_14",
                display_name="14日相对强弱指标",
                description=(
                    "Relative Strength Index using 14-period simple averages of gains and losses: "
                    "100 * avg_gain / (avg_gain + avg_loss) (Cutler's RSI; 50 if no movement)."
                ),
                category="technical",
                formula="100 * mean(max(diff,0),14) / (mean(max(diff,0),14) + mean(max(-diff,0),14))",
                kind="rsi",
                required_fields=["adjusted_close"],
                window=14,
                lookback=15,
                min_observations=14,
                direction="higher_is_better",
                hypothesis="RSI 高位代表超买、低位代表超卖；强弱指标在趋势与反转间存在争议，需实证检验。",
                dependency=["adjusted_close"],
                notes="Simple-average (Cutler) variant, not Wilder's recursive smoothing; formula is explicit.",
            ),
            make_def(
                "atr_14",
                display_name="14日平均真实波幅",
                description=(
                    "Average True Range over 14 observations: mean(max(high-low, "
                    "|high-prev_close|, |low-prev_close|)) on adjusted prices."
                ),
                category="technical",
                formula="mean(TR_t, 14), TR = max(H-L, |H-C_(t-1)|, |L-C_(t-1)|)",
                kind="atr",
                required_fields=["high", "low", "adjusted_close"],
                window=14,
                lookback=15,
                min_observations=14,
                direction="lower_is_better",
                hypothesis="真实波幅综合跳空与日内波动，衡量交易风险与止损宽度需求。",
                dependency=["high", "low", "adjusted_close"],
            ),
            make_def(
                "high_low_range_20",
                display_name="20日平均高低价差率",
                description="Mean relative intraday range over 20 observations: mean((adj_high - adj_low) / adj_close).",
                category="technical",
                formula="mean((adj_high_t - adj_low_t) / adj_close_t, window=20)",
                kind="high_low_range",
                required_fields=["high", "low", "adjusted_close"],
                window=20,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="相对日内价差反映微观波动与流动性成本，偏高可能对应高波动与低流动性。",
                dependency=["high", "low", "adjusted_close"],
            ),
        ]
    )
    return defs
