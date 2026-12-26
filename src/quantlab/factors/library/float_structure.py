"""Share-structure factors (Phase 3.3): float ratio, restricted ratio, 60-day share change.

All are point-in-time: total shares use the cninfo/Baidu as-of ``available_date``
join, float shares prefer daily Sina ``outstanding_share`` (as-of exact trade
date) and fall back to cninfo 已流通股份.  ``float_ratio`` and
``restricted_ratio`` are share-structure proxies only — they are NOT free-float
ratios and say nothing about strategic holdings beyond the restricted-share
proxy ``1 - float/total``.
"""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    return [
        make_def(
            "float_ratio",
            display_name="流通比例",
            description=(
                "Point-in-time float ratio = float_shares_asof(t) / total_shares_asof(t). "
                "Float shares prefer daily Sina outstanding_share (A-share circulating shares) and "
                "fall back to cninfo 已流通股份; total shares use cninfo 总股本 / flagged "
                "Baidu-implied estimates as-of available_date. Share-structure proxy only — not a "
                "free-float (non-strategic) ratio."
            ),
            category="share_structure",
            formula="float_shares_asof(t) / total_shares_asof(t)",
            kind="float_ratio",
            required_fields=["close", "total_shares_asof", "float_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis=(
                "低流通比例意味着可交易筹码少（常见于次新股/限售股占比高），可能放大波动与"
                "投机溢价；但它也是次新股与解禁结构的代理，需与上市年限、流通市值区分。"
            ),
            dependency=["stock_bars.close", "share_capital.total_shares", "float_shares_daily.float_shares"],
            notes="Algebraic relation: log(float_market_cap) = log(market_cap) + log(float_ratio).",
        ),
        make_def(
            "restricted_ratio",
            display_name="受限比例(股本结构代理)",
            description=(
                "restricted_ratio = 1 - float_shares_asof(t) / total_shares_asof(t). Share-structure "
                "proxy only; NOT historical restricted-share (限售股) count and NOT free-float."
            ),
            category="share_structure",
            formula="1 - float_shares_asof(t) / total_shares_asof(t)",
            kind="restricted_ratio",
            required_fields=["close", "total_shares_asof", "float_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="higher_is_better",
            hypothesis="受限比例高的股票可能面临未来解禁供给压力（事件研究另测，不用于选股）。",
            dependency=["stock_bars.close", "share_capital.total_shares", "float_shares_daily.float_shares"],
            notes="Proxy only; historical lock-up shares and unlock dates are not directly embedded.",
        ),
        make_def(
            "share_change_60d",
            display_name="60观察日流通股本变化率",
            description=(
                "Trailing change in daily float shares over the last 60 trading observations: "
                "float_shares_t / float_shares_{t-60} - 1. Uses Sina daily outstanding_share only; "
                "null when either observation is missing."
            ),
            category="share_structure",
            formula="float_shares_t / float_shares_{t-60} - 1",
            kind="share_change_60d",
            required_fields=["close", "float_shares_asof"],
            window=60,
            min_observations=60,
            lookback=60,
            direction="higher_is_better",
            hypothesis=(
                "近期流通股本大幅变化（解禁/增发/送转）会改变流通市值口径；该因子用于事后"
                "事件研究与数据质量过滤，不用于预测未来股本变化。"
            ),
            dependency=["stock_bars.close", "float_shares_daily.float_shares"],
            notes="Window = 60 trading observations; missing float shares yield null.",
        ),
    ]
