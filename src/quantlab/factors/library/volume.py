"""Volume-activity factors."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (5, 20):
        defs.append(
            make_def(
                f"volume_ratio_{w}",
                display_name=f"{w}日量比",
                description=(
                    f"Current volume divided by the mean volume of the previous {w} observations "
                    "(excluding today). Higher = abnormal trading activity."
                ),
                category="volume",
                formula=f"volume_t / mean(volume_(t-{w})..volume_(t-1))",
                kind="volume_ratio",
                required_fields=["volume"],
                window=w,
                lookback=w + 1,
                min_observations=w,
                direction="higher_is_better",
                hypothesis="异常放量可能反映信息流入或情绪过热，其后续收益方向需结合价格验证。",
                dependency=["volume"],
            )
        )
    defs.append(
        make_def(
            "volume_volatility_20",
            display_name="20日成交量波动率",
            description="Coefficient of variation of volume over 20 observations: std(volume)/mean(volume).",
            category="volume",
            formula="rolling_std(volume, 20, ddof=1) / rolling_mean(volume, 20)",
            kind="volume_volatility",
            required_fields=["volume"],
            window=20,
            min_observations=20,
            direction="lower_is_better",
            hypothesis="成交量波动剧烈反映交易行为不稳定与信息不确定性。",
            dependency=["volume"],
        )
    )
    return defs
