"""Strategy registry for portfolio selection.

A strategy only defines *selection* (which factor to rank, direction, how many
names, weighting rule). Execution, costs, constraints and accounting live in
the shared engine / execution / accounting layers, so adding a strategy does not
require touching the engine core.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from quantlab.factors.registry import FACTOR_SPECS, factor_spec, normalize_factor

STRATEGY_IMPLEMENTATION_VERSION = "1"


@dataclass(frozen=True)
class StrategySpec:
    name: str
    description: str
    factor: str | None  # canonical factor name, "*" = configurable, None = none
    direction: str  # "top" | "bottom" | "equal"
    selection_mode: str  # "factor_top_k" | "equal_weight_all"
    default_top_n: int
    default_window: int
    version: str = STRATEGY_IMPLEMENTATION_VERSION

    @property
    def requires_factor(self) -> bool:
        return self.factor is not None

    @property
    def factor_configurable(self) -> bool:
        return self.factor == "*"


STRATEGY_SPECS: dict[str, StrategySpec] = {
    "reversal_20": StrategySpec(
        name="reversal_20",
        description=(
            "Single-factor reversal strategy: rank eligible stocks by reversal_20 "
            "(-20-observation return) descending, long the top-K equal weight, "
            "rebalanced on the configured schedule at the next trading day's open."
        ),
        factor="reversal_20",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=30,
        default_window=20,
    ),
    "cross_sectional_momentum": StrategySpec(
        name="cross_sectional_momentum",
        description=(
            "Cross-sectional momentum: rank eligible stocks by momentum_20 descending, "
            "long top-K equal weight at the next open."
        ),
        factor="momentum_20",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=20,
        default_window=20,
    ),
    "cross_sectional_low_vol": StrategySpec(
        name="cross_sectional_low_vol",
        description=(
            "Cross-sectional low volatility: rank eligible stocks by volatility_20 "
            "ascending, long top-K equal weight at the next open."
        ),
        factor="volatility_20",
        direction="bottom",
        selection_mode="factor_top_k",
        default_top_n=20,
        default_window=20,
    ),
    "single_factor_top": StrategySpec(
        name="single_factor_top",
        description=(
            "Generic single-factor top-K strategy; choose any registered factor via "
            "config factor and lookback_days, long the highest factor values."
        ),
        factor="*",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=20,
        default_window=20,
    ),
    "single_factor_bottom": StrategySpec(
        name="single_factor_bottom",
        description=(
            "Generic single-factor bottom-K strategy; choose any registered factor via "
            "config factor and lookback_days, long the lowest factor values."
        ),
        factor="*",
        direction="bottom",
        selection_mode="factor_top_k",
        default_top_n=20,
        default_window=20,
    ),
    "equal_weight": StrategySpec(
        name="equal_weight",
        description=(
            "Equal-weight every eligible stock in the point-in-time universe (no factor), "
            "rebalanced on the configured schedule with the same costs, lots and dividend "
            "mechanics as the factor strategies."
        ),
        factor=None,
        direction="equal",
        selection_mode="equal_weight_all",
        default_top_n=0,
        default_window=0,
    ),
    "custom_weights": StrategySpec(
        name="custom_weights",
        description=(
            "Static custom target weights: the config lists symbol -> target weight; "
            "only eligible symbols are bought and weights are applied as given (must leave "
            "the configured cash reserve)."
        ),
        factor=None,
        direction="equal",
        selection_mode="custom_weights",
        default_top_n=0,
        default_window=0,
    ),
    # ---- Phase 3.1 selection benchmark strategies -------------------------
    "extreme_momentum": StrategySpec(
        name="extreme_momentum",
        description=(
            "Extreme momentum: rank eligible stocks by momentum_20 (+20-observation return) "
            "descending, long the top-K equal weight (largest past 20-day gainers)."
        ),
        factor="momentum_20",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=30,
        default_window=20,
    ),
    "high_volatility": StrategySpec(
        name="high_volatility",
        description=(
            "High volatility: rank eligible stocks by volatility_20 descending, long the "
            "top-K equal weight (highest 20-day realised volatility)."
        ),
        factor="volatility_20",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=30,
        default_window=20,
    ),
    "low_liquidity": StrategySpec(
        name="low_liquidity",
        description=(
            "Low liquidity: rank eligible stocks by amount_mean_20 ascending, long the "
            "top-K equal weight (lowest 20-day average traded amount)."
        ),
        factor="amount_mean_20",
        direction="bottom",
        selection_mode="factor_top_k",
        default_top_n=30,
        default_window=20,
    ),
    "high_liquidity": StrategySpec(
        name="high_liquidity",
        description=(
            "High liquidity: rank eligible stocks by amount_mean_20 descending, long the "
            "top-K equal weight (highest 20-day average traded amount)."
        ),
        factor="amount_mean_20",
        direction="top",
        selection_mode="factor_top_k",
        default_top_n=30,
        default_window=20,
    ),
    "rank_band_reversal": StrategySpec(
        name="rank_band_reversal",
        description=(
            "Rank-band reversal: rank eligible stocks by reversal_20 descending (rank 1 = "
            "largest past 20-day decline); restrict to ranks [rank_start, rank_end]; either "
            "sample top_n names uniformly with a deterministic seed (rank_sample=random) or "
            "hold the whole band equal weight (rank_sample=all)."
        ),
        factor="reversal_20",
        direction="top",
        selection_mode="factor_rank_band",
        default_top_n=30,
        default_window=20,
    ),
    "rank_quantile_reversal": StrategySpec(
        name="rank_quantile_reversal",
        description=(
            "Rank-group reversal: rank eligible stocks by reversal_20 descending (rank 1 = "
            "largest past 20-day decline), split the cross-section into rank_groups equal-count "
            "groups and hold group rank_group equal weight (group 1 = largest losers)."
        ),
        factor="reversal_20",
        direction="top",
        selection_mode="factor_quantile_group",
        default_top_n=0,
        default_window=20,
    ),
    "random_selection": StrategySpec(
        name="random_selection",
        description=(
            "Random selection: every rebalance draw top_n eligible stocks uniformly without "
            "replacement from the point-in-time investable universe using a deterministic seed "
            "derived from (random_seed, signal date)."
        ),
        factor=None,
        direction="equal",
        selection_mode="random_selection",
        default_top_n=30,
        default_window=0,
    ),
    "matched_random": StrategySpec(
        name="matched_random",
        description=(
            "Matched random benchmark: at each rebalance, profile the low-liquidity top_n "
            "selections on PIT matching buckets (market cap, float cap, price, volatility, "
            "liquidity, turnover, industry) and draw the same number of eligible stocks "
            "uniformly from the matching cells using a deterministic seed."
        ),
        factor=None,
        direction="equal",
        selection_mode="matched_random",
        default_top_n=30,
        default_window=0,
    ),
    "double_sort": StrategySpec(
        name="double_sort",
        description=(
            "Double-sort portfolio: rank the eligible universe by a primary factor and a "
            "secondary factor into equal-count buckets (e.g. 5x5), hold one primary x secondary "
            "cell equal weight at the next open."
        ),
        factor=None,
        direction="equal",
        selection_mode="double_sort",
        default_top_n=0,
        default_window=0,
    ),
    "random_buy_and_hold": StrategySpec(
        name="random_buy_and_hold",
        description=(
            "Random buy-and-hold: at the first rebalance draw top_n eligible stocks uniformly "
            "without replacement with a deterministic seed and hold them; no scheduled "
            "rebalancing (delisted holdings are settled under the configured policy)."
        ),
        factor=None,
        direction="equal",
        selection_mode="random_buy_and_hold",
        default_top_n=30,
        default_window=0,
    ),
    "optimized_weights": StrategySpec(
        name="optimized_weights",
        description=(
            "Portfolio-optimization strategy: use precomputed PIT per-signal-date target "
            "weights supplied through target_weight_panel (Phase 3.5 optimizer output); "
            "execution, costs, lots, limits and accounting are handled by the shared engine."
        ),
        factor=None,
        direction="equal",
        selection_mode="weight_panel",
        default_top_n=0,
        default_window=0,
    ),
}

STRATEGY_ALIASES: dict[str, str] = {
    "reversal": "reversal_20",
    "reversal_20": "reversal_20",
    "momentum": "cross_sectional_momentum",
    "xs_momentum": "cross_sectional_momentum",
    "cross_sectional_momentum": "cross_sectional_momentum",
    "low_vol": "cross_sectional_low_vol",
    "low_volatility": "cross_sectional_low_vol",
    "xs_low_vol": "cross_sectional_low_vol",
    "cross_sectional_low_vol": "cross_sectional_low_vol",
    "cross_sectional_low_volatility": "cross_sectional_low_vol",
    "equal_weight": "equal_weight",
    "equalweight": "equal_weight",
    "equal": "equal_weight",
    "custom_weights": "custom_weights",
    "custom": "custom_weights",
    "fixed_weights": "custom_weights",
    "single_factor_top": "single_factor_top",
    "factor_top": "single_factor_top",
    "top_k": "single_factor_top",
    "single_factor_bottom": "single_factor_bottom",
    "factor_bottom": "single_factor_bottom",
    "bottom_k": "single_factor_bottom",
    # Phase 3.1 canonical names + aliases
    "extreme_momentum": "extreme_momentum",
    "high_volatility": "high_volatility",
    "low_liquidity": "low_liquidity",
    "high_liquidity": "high_liquidity",
    "rank_band_reversal": "rank_band_reversal",
    "rank_quantile_reversal": "rank_quantile_reversal",
    "random_selection": "random_selection",
    "random_buy_and_hold": "random_buy_and_hold",
    "matched_random": "matched_random",
    "matched_random_selection": "matched_random",
    "double_sort": "double_sort",
    "double_sort_portfolio": "double_sort",
    "extreme_reversal": "reversal_20",
    "moderate_reversal_1": "rank_band_reversal",
    "moderate_reversal_2": "rank_band_reversal",
    "moderate_reversal_3": "rank_band_reversal",
    "random": "random_selection",
    "random_weekly": "random_selection",
    "random_buy_hold": "random_buy_and_hold",
    "buy_and_hold_random": "random_buy_and_hold",
    "optimized_weights": "optimized_weights",
    "weight_panel": "optimized_weights",
    "high_vol": "high_volatility",
    "low_liq": "low_liquidity",
    "high_liq": "high_liquidity",
    "rank_group_reversal": "rank_quantile_reversal",
}


def _norm(value: str) -> str:
    return str(value).strip().lower().replace("-", "_").replace(" ", "_")


def normalize_strategy(value: str) -> str:
    key = _norm(value)
    if key in STRATEGY_ALIASES:
        return STRATEGY_ALIASES[key]
    raise ValueError(
        f"unsupported strategy {value!r}; available: {', '.join(sorted(STRATEGY_SPECS))}"
    )


def strategy_spec(name: str) -> StrategySpec:
    return STRATEGY_SPECS[normalize_strategy(name)]


def validate_config_fields(config: Any) -> None:
    """Validate/normalize strategy <-> factor <-> window fields on a config."""
    spec = STRATEGY_SPECS[config.strategy]
    factor = config.factor
    if spec.factor is None:
        if factor != "":
            raise ValueError(f"strategy {spec.name!r} takes no factor; got {factor!r}")
        return
    if factor == "":
        if spec.factor_configurable:
            raise ValueError(f"strategy {spec.name!r} requires an explicit factor (see `quantlab factor list`)")
        factor = spec.factor
        object.__setattr__(config, "factor", factor)
    elif spec.factor_configurable:
        object.__setattr__(config, "factor", normalize_factor(factor))
    elif factor != spec.factor:
        raise ValueError(
            f"strategy {spec.name!r} requires factor {spec.factor!r}; got {factor!r} "
            "(use single_factor_top/bottom for an arbitrary factor)"
        )
    fspec = factor_spec(config.factor)
    if config.lookback_days <= 0:
        object.__setattr__(config, "lookback_days", fspec.window)
    elif config.lookback_days != fspec.window and not spec.factor_configurable:
        raise ValueError(
            f"lookback_days {config.lookback_days} conflicts with factor {fspec.name} "
            f"default window {fspec.window}; use the matching factor name, a generic "
            "single_factor_top/bottom strategy, or omit lookback_days"
        )


def list_strategies() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in sorted(STRATEGY_SPECS):
        spec = STRATEGY_SPECS[name]
        fspec = factor_spec(spec.factor) if spec.factor and spec.factor != "*" else None
        out.append(
            {
                "name": spec.name,
                "description": spec.description,
                "factor": spec.factor,
                "direction": spec.direction,
                "selection_mode": spec.selection_mode,
                "default_top_n": spec.default_top_n,
                "default_lookback": spec.default_window,
                "version": spec.version,
                "factor_description": fspec.description if fspec else None,
                "available_factors": sorted(FACTOR_SPECS) if spec.factor_configurable else None,
                "parameters": {
                    "rebalance": "daily | weekly | monthly | every_n",
                    "top_n": spec.default_top_n,
                    "max_weight": 0.10,
                    "cash_buffer": 0.02,
                    "min_listing_days": 0,
                },
            }
        )
    return out
