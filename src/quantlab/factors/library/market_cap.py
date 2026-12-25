"""Market-cap and raw-price factors (Phase 3.2).

All market-cap factors are point-in-time: shares are joined as-of the signal
date using ``available_date`` (the date a share count became known/effective),
never future share counts. ``free_float_market_cap`` requires historical
free-float share data that is unavailable from probed legal public sources and
is registered as ``data_availability='unavailable'`` (computing it returns an
empty panel — never synthetic values).
"""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library.common import make_def


def definitions() -> list[FactorDefinition]:
    return [
        make_def(
            "market_cap",
            display_name="总市值",
            description=(
                "Point-in-time total market cap: raw_close_t * total_shares_asof(t), where "
                "total_shares_asof uses the latest share_capital record with available_date <= t "
                "(cninfo p_stock2215 总股本; estimated Baidu-implied values flagged is_estimated). "
                "Unit: CNY. Lower = smaller company."
            ),
            category="market_cap",
            formula="raw_close_t * total_shares(asof available_date<=t)",
            kind="market_cap",
            required_fields=["close", "total_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis=(
                "小市值效应（size effect）：规模较小的公司可能承担更高的流动性/信息风险，"
                "因而要求更高的预期收益；但小市值也常与壳价值、ST与操纵风险重叠。"
            ),
            dependency=["stock_bars.close", "share_capital.total_shares", "share_capital.available_date"],
            notes="PIT join on available_date; no future share backfill.",
        ),
        make_def(
            "float_market_cap",
            display_name="流通市值",
            description=(
                "Point-in-time float market cap: raw_close_t * float_shares_asof(t). Float shares "
                "use daily Sina outstanding_share (float_shares_daily, exact trade date/as-of) when "
                "available, else cninfo 已流通股份 as-of available_date. Unit: CNY."
            ),
            category="market_cap",
            formula="raw_close_t * float_shares(asof t)",
            kind="float_market_cap",
            required_fields=["close", "float_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="流通市值更贴近可交易规模与流动性约束，是低流动性/小微盘暴露的核心代理。",
            dependency=["stock_bars.close", "float_shares_daily.float_shares", "share_capital.float_shares"],
            notes="Daily Sina outstanding_share preferred; cninfo float shares as fallback.",
        ),
        make_def(
            "free_float_market_cap",
            display_name="自由流通市值",
            description=(
                "Free-float market cap: raw_close * free_float_shares. UNAVAILABLE: probed legal "
                "public sources do not expose historical free-float share counts (excluding "
                "strategic/restricted holdings); computing this factor returns an empty panel."
            ),
            category="market_cap",
            formula="raw_close_t * free_float_shares_t (unavailable)",
            kind="unavailable",
            required_fields=["free_float_shares"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="自由流通市值是更准确的规模/流动性口径，但历史数据不可得，不能以流通股本冒充。",
            dependency=["free_float_share_history(unavailable)"],
            data_availability="unavailable",
            notes="Recorded gap: no historical free-float share count in AKShare/BaoStock/CSIndex.",
        ),
        make_def(
            "log_market_cap",
            display_name="对数总市值",
            description="Natural log of point-in-time total market cap (ln(raw_close_t * total_shares_asof)).",
            category="market_cap",
            formula="ln(raw_close_t * total_shares_asof)",
            kind="log_market_cap",
            required_fields=["close", "total_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="对数市值缓解右偏与量纲问题，适合横截面回归与排序。",
            dependency=["stock_bars.close", "share_capital.total_shares"],
        ),
        make_def(
            "log_float_market_cap",
            display_name="对数流通市值",
            description="Natural log of point-in-time float market cap.",
            category="market_cap",
            formula="ln(raw_close_t * float_shares_asof)",
            kind="log_float_market_cap",
            required_fields=["close", "float_shares_asof"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="对数流通市值是流动性溢价的常用控制变量。",
            dependency=["stock_bars.close", "float_shares_daily.float_shares", "share_capital.float_shares"],
        ),
        make_def(
            "raw_close",
            display_name="原始收盘价",
            description="Unadjusted raw closing price on the signal date (CNY/share).",
            category="price",
            formula="close_t",
            kind="raw_close",
            required_fields=["close"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="低价股效应：低价股票常伴随更高的波动、ST/退市风险与散户偏好，收益来源需要与流动性/小市值区分。",
            dependency=["stock_bars.close"],
            notes="Unadjusted price; execution/lot constraints use the same raw price.",
        ),
        make_def(
            "log_price",
            display_name="对数收盘价",
            description="Natural log of raw close: ln(close_t).",
            category="price",
            formula="ln(close_t)",
            kind="log_price",
            required_fields=["close"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="对数价格用于线性回归与中性化，缓解价格水平右偏。",
            dependency=["stock_bars.close"],
        ),
        make_def(
            "price_percentile",
            display_name="价格横截面百分位",
            description=(
                "Cross-sectional percentile rank (average ties) of raw close among valid stocks on "
                "the same date, mapped to (0, 1]; 1 = most expensive price that day."
            ),
            category="price",
            formula="rank_pct(close_t | cross-section at t)",
            kind="price_percentile",
            required_fields=["close"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="lower_is_better",
            hypothesis="价格百分位剔除时代价格水平差异，用于刻画低价股暴露。",
            dependency=["stock_bars.close"],
            notes="Per-date cross-sectional statistic only; no full-sample scaling.",
        ),
        make_def(
            "low_price",
            display_name="低价股标识",
            description="Low-price indicator: 1 if raw close < threshold (default 5.0 CNY), else 0.",
            category="price",
            formula="1[close_t < threshold], threshold=5.0",
            kind="low_price",
            required_fields=["close"],
            window=1,
            min_observations=1,
            lookback=1,
            direction="higher_is_better",
            hypothesis="低于5元的股票常被视为低价股/壳资源候选；该因子只做暴露诊断与对照，不预设方向。",
            dependency=["stock_bars.close"],
            parameters={"threshold": 5.0},
            notes="Threshold is a diagnostic definition parameter (not tuned on returns).",
        ),
    ]
