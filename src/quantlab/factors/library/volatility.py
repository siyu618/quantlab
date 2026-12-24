"""Volatility and range factors."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def

_OHLC = ["open", "high", "low", "adjusted_close"]


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (5, 20, 60):
        defs.append(
            make_def(
                f"volatility_{w}",
                display_name=f"{w}日波动率",
                description=(
                    f"Sample standard deviation (ddof=1) of daily adjusted-close returns over "
                    f"the trailing {w} observations (requires {w} returns)."
                ),
                category="volatility",
                formula=f"rolling_std(adj_close_t / adj_close_(t-1) - 1, window={w}, ddof=1)",
                kind="rolling_std_returns",
                required_fields=["adjusted_close"],
                window=w,
                lookback=w + 1,
                min_observations=w,
                direction="lower_is_better",
                hypothesis=(
                    "高波动股票往往伴随更高的风险溢价要求与更大的投机关注，"
                    "在 A 股中低波动异象可能带来更好的风险调整收益。"
                ),
                dependency=["adjusted_close"],
            )
        )
    defs.extend(
        [
            make_def(
                "downside_volatility_20",
                display_name="20日下行波动率",
                description=(
                    "Downside semi-deviation of daily returns over 20 observations: "
                    "sqrt(sum(min(r,0)^2)/(n-1))."
                ),
                category="volatility",
                formula="sqrt(sum(min(r_t, 0)^2, window=20) / (n - 1))",
                kind="downside_volatility",
                required_fields=["adjusted_close"],
                window=20,
                lookback=21,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="投资者更关注下行风险；下行波动可能比总波动更贴近实际风险厌恶。",
                dependency=["adjusted_close"],
            ),
            make_def(
                "upside_volatility_20",
                display_name="20日上行波动率",
                description=(
                    "Upside semi-deviation of daily returns over 20 observations: "
                    "sqrt(sum(max(r,0)^2)/(n-1))."
                ),
                category="volatility",
                formula="sqrt(sum(max(r_t, 0)^2, window=20) / (n - 1))",
                kind="upside_volatility",
                required_fields=["adjusted_close"],
                window=20,
                lookback=21,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="上行波动刻画正收益尾部，与下行波动共同描述收益分布的不对称性。",
                dependency=["adjusted_close"],
            ),
            make_def(
                "amplitude_20",
                display_name="20日振幅",
                description=(
                    "Mean daily amplitude over 20 observations: mean((adj_high - adj_low) / "
                    "previous adj_close)."
                ),
                category="volatility",
                formula="mean((adj_high_t - adj_low_t) / adj_close_(t-1), window=20)",
                kind="amplitude",
                required_fields=_OHLC,
                window=20,
                lookback=21,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="日内振幅反映交易拥挤度与情绪波动，是已实现波动的日内补充度量。",
                dependency=["high", "low", "adjusted_close"],
            ),
            make_def(
                "max_drawdown_20",
                display_name="20日最大回撤",
                description=(
                    "Maximum peak-to-trough drawdown magnitude over trailing 20 adjusted closes "
                    "(1 - P_j / max_{i<=j} P_i, positive)."
                ),
                category="volatility",
                formula="max_{i<=j in last 20 closes} (1 - P_j / P_i)",
                kind="max_drawdown",
                required_fields=["adjusted_close"],
                window=20,
                lookback=20,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="尾部回撤比波动率更能刻画持有体验与恐慌抛售风险。",
                dependency=["adjusted_close"],
            ),
            make_def(
                "max_drawdown_60",
                display_name="60日最大回撤",
                description=(
                    "Maximum peak-to-trough drawdown magnitude over trailing 60 adjusted closes "
                    "(1 - P_j / max_{i<=j} P_i, positive)."
                ),
                category="volatility",
                formula="max_{i<=j in last 60 closes} (1 - P_j / P_i)",
                kind="max_drawdown",
                required_fields=["adjusted_close"],
                window=60,
                lookback=60,
                min_observations=60,
                direction="lower_is_better",
                hypothesis="中期回撤衡量趋势破坏后的恢复难度；与短窗口回撤为同一公式的不同参数版本。",
                dependency=["adjusted_close"],
            ),
        ]
    )
    return defs
