"""Factor framework: registry, vectorized computation, versioning/cache, diagnostics."""

from quantlab.factors.base import (
    FactorDefinition,
    FactorRegistry,
    FactorWindowConfig,
    default_max_calendar_span,
    get_default_registry,
    resolve_definition,
)
from quantlab.factors.cache import FactorStore, factor_cache_key
from quantlab.factors.compute import (
    FACTOR_PANEL_SCHEMA,
    compute_factor_diagnostics,
    compute_factor_panel,
    factor_cache_path,
    factor_summary,
    factor_version_id,
    save_factor_panel,
)
from quantlab.factors.preprocessing import (
    NeutralizationUnavailableError,
    PreprocessConfig,
    PreprocessResult,
    preprocess_panel,
)
from quantlab.factors.registry import (
    FACTOR_IMPLEMENTATION_VERSION,
    FACTOR_SPECS,
    FactorSpec,
    factor_definition,
    factor_spec,
    list_all_factors,
    list_factors,
    normalize_factor,
)

__all__ = [
    "FACTOR_IMPLEMENTATION_VERSION",
    "FACTOR_PANEL_SCHEMA",
    "FACTOR_SPECS",
    "FactorDefinition",
    "FactorRegistry",
    "FactorSpec",
    "FactorStore",
    "FactorWindowConfig",
    "NeutralizationUnavailableError",
    "PreprocessConfig",
    "PreprocessResult",
    "default_max_calendar_span",
    "factor_cache_key",
    "factor_definition",
    "get_default_registry",
    "list_all_factors",
    "preprocess_panel",
    "resolve_definition",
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
