"""Factor framework: registry, vectorized computation, versioning/cache, diagnostics."""

from quantlab.factors.compute import (
    FACTOR_PANEL_SCHEMA,
    compute_factor_diagnostics,
    compute_factor_panel,
    factor_cache_path,
    factor_summary,
    factor_version_id,
    save_factor_panel,
)
from quantlab.factors.registry import (
    FACTOR_IMPLEMENTATION_VERSION,
    FACTOR_SPECS,
    FactorSpec,
    factor_spec,
    list_factors,
    normalize_factor,
)

__all__ = [
    "FACTOR_IMPLEMENTATION_VERSION",
    "FACTOR_PANEL_SCHEMA",
    "FACTOR_SPECS",
    "FactorSpec",
    "compute_factor_diagnostics",
    "compute_factor_panel",
    "factor_cache_path",
    "factor_spec",
    "factor_summary",
    "factor_version_id",
    "list_factors",
    "normalize_factor",
    "save_factor_panel",
]
