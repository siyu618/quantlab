"""Built-in factor library (39 base price/volume factors across 6 categories)."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library import (
    liquidity,
    momentum,
    price_volume,
    technical,
    volatility,
    volume,
)


def builtin_definitions() -> list[FactorDefinition]:
    defs: list[FactorDefinition] = []
    defs.extend(momentum.definitions())
    defs.extend(volatility.definitions())
    defs.extend(liquidity.definitions())
    defs.extend(volume.definitions())
    defs.extend(price_volume.definitions())
    defs.extend(technical.definitions())
    seen: set[str] = set()
    for d in defs:
        if d.factor_id in seen:
            raise ValueError(f"duplicate built-in factor id {d.factor_id}")
        seen.add(d.factor_id)
    return defs


__all__ = ["builtin_definitions", "liquidity", "momentum", "price_volume", "technical", "volatility", "volume"]
