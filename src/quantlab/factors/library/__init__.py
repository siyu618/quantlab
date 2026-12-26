"""Built-in factor library (39 base price/volume factors across 6 categories)."""

from __future__ import annotations

from quantlab.factors.base import FactorDefinition
from quantlab.factors.library import (
    float_structure,
    liquidity,
    market_cap,
    momentum,
    price_volume,
    risk_liquidity,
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
    defs.extend(market_cap.definitions())
    defs.extend(risk_liquidity.definitions())
    defs.extend(float_structure.definitions())
    seen: set[str] = set()
    for d in defs:
        if d.factor_id in seen:
            raise ValueError(f"duplicate built-in factor id {d.factor_id}")
        seen.add(d.factor_id)
    return defs


__all__ = [
    "builtin_definitions",
    "liquidity",
    "market_cap",
    "momentum",
    "price_volume",
    "float_structure",
    "risk_liquidity",
    "technical",
    "volatility",
    "volume",
]
