"""Helpers for declaring built-in factor definitions."""

from __future__ import annotations

from typing import Any

from quantlab.factors.base import FactorDefinition

AUTHOR = "quantlab"
CREATED_AT = "2026-01-01"
SOURCE = "builtin:quantlab.factors.library"


def make_def(
    factor_id: str,
    *,
    display_name: str,
    description: str,
    category: str,
    formula: str,
    kind: str,
    required_fields: list[str],
    window: int,
    min_observations: int | None = None,
    direction: str = "higher_is_better",
    hypothesis: str = "",
    dependency: list[str] | None = None,
    notes: str = "",
    parameters: dict[str, Any] | None = None,
    lookback: int | None = None,
    data_availability: str = "available",
) -> FactorDefinition:
    params: dict[str, Any] = {"window": int(window)}
    if parameters:
        params.update(parameters)
    return FactorDefinition(
        factor_id=factor_id,
        name=factor_id,
        display_name=display_name,
        description=description,
        category=category,
        formula=formula,
        required_fields=tuple(required_fields),
        parameters=tuple(sorted(params.items())),
        lookback=int(lookback if lookback is not None else window),
        min_observations=int(min_observations if min_observations is not None else window),
        direction=direction,
        frequency="daily",
        version="1.0.0",
        author=AUTHOR,
        created_at=CREATED_AT,
        source=SOURCE,
        hypothesis=hypothesis,
        dependency=tuple(dependency or []),
        implementation_kind=kind,
        notes=notes,
        data_availability=data_availability,
    )
