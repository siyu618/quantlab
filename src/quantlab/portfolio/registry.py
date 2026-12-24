"""Compatibility re-exports: strategy/factor registries now live in dedicated packages."""

from quantlab.factors.registry import (
    FACTOR_SPECS,
    FactorSpec,
    factor_spec,
    list_factors,
    normalize_factor,
)
from quantlab.strategies.registry import (
    STRATEGY_SPECS,
    StrategySpec,
    list_strategies,
    normalize_strategy,
    strategy_spec,
    validate_config_fields,
)

__all__ = [
    "FACTOR_SPECS",
    "STRATEGY_SPECS",
    "FactorSpec",
    "StrategySpec",
    "factor_spec",
    "list_factors",
    "list_strategies",
    "normalize_factor",
    "normalize_strategy",
    "strategy_spec",
    "validate_config_fields",
]
