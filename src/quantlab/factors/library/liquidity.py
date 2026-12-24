"""Liquidity and trading-activity factors."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (5, 20, 60):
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
                direction="higher_is_better",
                hypothesis=(
                    "成交额是流动性与规模的代理变量；低流动性股票可能要求流动性溢价，"
                    "但也是交易约束与冲击成本的来源。"
                ),
                dependency=["amount"],
            )
        )
    defs.extend(
        [
            make_def(
                "amihud_20",
                display_name="20日Amihud非流动性",
                description=(
                    "Amihud illiquidity: mean(|daily return| / amount) * 1e9 over 20 observations "
                    "(price impact per CNY traded). Higher = more illiquid."
                ),
                category="liquidity",
                formula="mean(|r_t| / amount_t, window=20) * 1e9",
                kind="amihud",
                required_fields=["adjusted_close", "amount"],
                window=20,
                lookback=21,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="单位成交额引起的价格变动越大，流动性越差、潜在冲击成本越高。",
                dependency=["adjusted_close", "amount"],
            ),
            make_def(
                "zero_volume_ratio_20",
                display_name="20日零成交比例",
                description=(
                    "Fraction of the last 20 valid observations with volume <= 0 "
                    "(suspension / carried-close rows)."
                ),
                category="liquidity",
                formula="mean(1[volume_t <= 0], window=20)",
                kind="zero_volume_ratio",
                required_fields=["volume"],
                window=20,
                min_observations=20,
                direction="lower_is_better",
                hypothesis="频繁零成交意味着极低流动性与无法及时成交的风险。",
                dependency=["volume"],
            ),
        ]
    )
    return defs
