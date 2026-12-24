"""Momentum and reversal factors (price-based, total-return adjusted close)."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def

_ADJ = ["adjusted_close"]


def _reversal(w: int) -> FactorDefinition:
    return make_def(
        f"reversal_{w}",
        display_name=f"{w}日反转",
        description=(
            f"Negative trailing {w}-observation return: -(adj_close_t / adj_close_(t-{w}) - 1). "
            "Higher = larger past decline."
        ),
        category="momentum_reversal",
        formula=f"-(adj_close_t / adj_close_(t-{w}) - 1)",
        kind="reversal",
        required_fields=_ADJ,
        window=w,
        direction="higher_is_better",
        hypothesis=(
            "短期内过度下跌的股票可能因流动性补偿、过度反应或均值回归而在随后反弹；"
            "该假设与动量假设相反，需用数据检验其稳定性与尾部风险。"
        ),
        dependency=["adjusted_close"],
    )


def _momentum(w: int) -> FactorDefinition:
    return make_def(
        f"momentum_{w}",
        display_name=f"{w}日动量",
        description=(
            f"Trailing {w}-observation total return: adj_close_t / adj_close_(t-{w}) - 1. "
            "Higher = stronger past momentum."
        ),
        category="momentum_reversal",
        formula=f"adj_close_t / adj_close_(t-{w}) - 1",
        kind="momentum",
        required_fields=_ADJ,
        window=w,
        direction="higher_is_better",
        hypothesis=(
            "投资者反应不足与趋势延续可能使过去强势股票在未来继续跑赢；"
            "与同窗口反转因子互为相反数（符号约定差异）。"
        ),
        dependency=["adjusted_close"],
    )


def definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    for w in (5, 10, 20, 60):
        defs.append(_reversal(w))
    for w in (5, 20, 60, 120, 250):
        defs.append(_momentum(w))
    defs.append(
        make_def(
            "momentum_12_1",
            display_name="12-1月动量",
            description=(
                "12-month minus 1-month momentum: adj_close_(t-20) / adj_close_(t-250) - 1. "
                "Skips the most recent 20 trading observations (short-term reversal window)."
            ),
            category="momentum_reversal",
            formula="adj_close_(t-20) / adj_close_(t-250) - 1",
            kind="momentum_skip",
            required_fields=_ADJ,
            window=250,
            lookback=250,
            min_observations=250,
            parameters={"skip": 20},
            direction="higher_is_better",
            hypothesis=(
                "剔除最近一个月（短期反转较强）后的中期动量能更纯净地捕捉趋势延续；"
                "是同一动量家族的不同参数化，不应视为独立 Alpha 来源。"
            ),
            dependency=["adjusted_close"],
        )
    )
    return defs
