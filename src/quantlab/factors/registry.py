"""Factor registry: names, formulas, default windows and implementation versions.

Every factor is computed per symbol on trailing observations only
(``shift`` / ``rolling_*`` with ``over("symbol")``). The factor ``version`` is
part of the factor version id together with the window, data version and input
hash so cached/exported factor results are traceable.
"""

from __future__ import annotations

from dataclasses import dataclass

FACTOR_IMPLEMENTATION_VERSION = "1"


@dataclass(frozen=True)
class FactorSpec:
    name: str
    kind: str  # reversal | momentum | volatility | amount_mean | volume_ratio
    window: int
    description: str
    higher_is_better: bool
    formula: str
    version: str = FACTOR_IMPLEMENTATION_VERSION


FACTOR_SPECS: dict[str, FactorSpec] = {
    "reversal_5": FactorSpec(
        name="reversal_5",
        kind="reversal",
        window=5,
        description="Short-term reversal: -(adjusted_close_t / adjusted_close_{t-5} - 1). Higher = larger past decline.",
        higher_is_better=True,
        formula="-(adj_close_t / adj_close_{t-5} - 1)",
    ),
    "reversal_10": FactorSpec(
        name="reversal_10",
        kind="reversal",
        window=10,
        description="Short-term reversal: -(adjusted_close_t / adjusted_close_{t-10} - 1). Higher = larger past decline.",
        higher_is_better=True,
        formula="-(adj_close_t / adj_close_{t-10} - 1)",
    ),
    "reversal_20": FactorSpec(
        name="reversal_20",
        kind="reversal",
        window=20,
        description="Reversal: -(adjusted_close_t / adjusted_close_{t-20} - 1). Higher = larger past 20-observation decline.",
        higher_is_better=True,
        formula="-(adj_close_t / adj_close_{t-20} - 1)",
    ),
    "momentum_20": FactorSpec(
        name="momentum_20",
        kind="momentum",
        window=20,
        description="Momentum: adjusted_close_t / adjusted_close_{t-20} - 1. Higher = stronger past return.",
        higher_is_better=True,
        formula="adj_close_t / adj_close_{t-20} - 1",
    ),
    "momentum_60": FactorSpec(
        name="momentum_60",
        kind="momentum",
        window=60,
        description="Momentum: adjusted_close_t / adjusted_close_{t-60} - 1. Higher = stronger past return.",
        higher_is_better=True,
        formula="adj_close_t / adj_close_{t-60} - 1",
    ),
    "volatility_20": FactorSpec(
        name="volatility_20",
        kind="volatility",
        window=20,
        description="Realized volatility: sample std (ddof=1) of daily adjusted-close returns over 20 trailing observations. Lower is better for low-vol strategies.",
        higher_is_better=False,
        formula="rolling_std(adj_close_t / adj_close_{t-1} - 1, window=20, ddof=1)",
    ),
    "amount_mean_20": FactorSpec(
        name="amount_mean_20",
        kind="amount_mean",
        window=20,
        description="Liquidity/size proxy: trailing mean daily turnover amount (CNY) over 20 observations (unadjusted amount).",
        higher_is_better=True,
        formula="rolling_mean(amount, window=20)",
    ),
    "volume_ratio_20": FactorSpec(
        name="volume_ratio_20",
        kind="volume_ratio",
        window=20,
        description="Volume ratio: volume_t / mean(volume over the previous 20 observations, excluding today).",
        higher_is_better=True,
        formula="volume_t / rolling_mean(volume_{t-20..t-1}, window=20)",
    ),
}

FACTOR_ALIASES: dict[str, str] = {
    "momentum": "momentum_20",
    "mom": "momentum_20",
    "low_vol": "volatility_20",
    "low_volatility": "volatility_20",
    "volatility": "volatility_20",
    "vol": "volatility_20",
    "reversal": "reversal_20",
    "amount_mean": "amount_mean_20",
    "volume_ratio": "volume_ratio_20",
}


def _norm(value: str) -> str:
    return str(value).strip().lower().replace("-", "_").replace(" ", "_")


def normalize_factor(value: str | None) -> str:
    """Normalize a factor name / alias to its canonical factor_id.

    Accepts the eight legacy Phase 2 factors, all Phase 3 built-in factors and
    registered custom factors (see ``FactorRegistry``).
    """
    if value is None:
        return ""
    key = _norm(value)
    if not key or key in {"none", "null"}:
        return ""
    if key in FACTOR_SPECS:
        return key
    if key in FACTOR_ALIASES:
        return FACTOR_ALIASES[key]
    from quantlab.factors.base import FactorError, get_default_registry

    try:
        return get_default_registry().resolve_id(key)
    except FactorError as exc:
        raise ValueError(
            f"unsupported factor {value!r}; available: "
            f"{', '.join(sorted(get_default_registry()._definitions))}"
        ) from exc


def factor_definition(name: str, **overrides: object):
    """Return the full Phase 3 FactorDefinition (with optional overrides)."""
    from quantlab.factors.base import get_default_registry, resolve_definition

    registry = get_default_registry()
    key = normalize_factor(name)
    if not key:
        raise ValueError("factor name is empty")
    defn = registry.get(key)
    if overrides:
        params = overrides.pop("parameters", None)
        return resolve_definition(defn, parameters=params, **overrides)
    return defn


def factor_spec(name: str) -> FactorSpec:
    """Legacy FactorSpec view (works for both legacy and Phase 3 factors)."""
    key = normalize_factor(name)
    if not key:
        raise ValueError("factor name is empty")
    if key in FACTOR_SPECS:
        return FACTOR_SPECS[key]
    defn = factor_definition(key)
    return FactorSpec(
        name=defn.factor_id,
        kind=defn.implementation_kind,
        window=defn.window,
        description=defn.description,
        higher_is_better=defn.direction == "higher_is_better",
        formula=defn.formula,
        version=defn.version,
    )


def list_factors() -> list[dict[str, object]]:
    """Legacy Phase 2 registry view (the 8 original factors).

    Kept unchanged for backward compatibility; use :func:`list_all_factors` or
    ``FactorRegistry.list`` for the complete Phase 3 library.
    """
    return [
        {
            "name": spec.name,
            "kind": spec.kind,
            "window": spec.window,
            "description": spec.description,
            "higher_is_better": spec.higher_is_better,
            "formula": spec.formula,
            "version": spec.version,
        }
        for spec in sorted(FACTOR_SPECS.values(), key=lambda s: s.name)
    ]


def list_all_factors(
    *, include_disabled: bool = False, category: str | None = None
) -> list[dict[str, object]]:
    """Complete registered factor library (Phase 2 + Phase 3 + custom)."""
    from quantlab.factors.base import get_default_registry

    return get_default_registry().list(
        include_disabled=include_disabled, category=category
    )
