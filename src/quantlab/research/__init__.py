"""Phase 3 factor research platform: panel, forward returns, analytics, engine, reports."""

from quantlab.factors.base import (
    FactorDefinition,
    FactorRegistry,
    FactorWindowConfig,
    get_default_registry,
)
from quantlab.factors.cache import FactorStore, factor_cache_key
from quantlab.factors.preprocessing import (
    NeutralizationUnavailableError,
    PreprocessConfig,
    PreprocessResult,
    preprocess_panel,
)
from quantlab.research.common import (
    benjamini_hochberg,
    block_bootstrap_ci,
    newey_west_tstat,
    non_overlap_tstat,
    pearson_rows,
    rank_rows,
    spearman_rows,
)
from quantlab.research.correlation import (
    CorrelationConfig,
    correlation_analysis,
    orthogonalize_rows,
)
from quantlab.research.decay import DecayConfig, decay_analysis
from quantlab.research.diagnostics import (
    FactorAnalysisConfig,
    FactorAnalysisResult,
    run_factor_analysis,
)
from quantlab.research.engine import (
    FactorSpecConfig,
    ResearchConfig,
    load_research_config,
    research_config_from_mapping,
    run_research,
)
from quantlab.research.extreme import ExtremeConfig, extreme_analysis
from quantlab.research.forward_returns import (
    DEFAULT_HORIZONS,
    RETURN_MODES,
    SAMPLES,
    ForwardReturnCalculator,
    ForwardReturnConfig,
)
from quantlab.research.ic import IcConfig, analyze_ic, cross_sectional_ic, summarize_ic
from quantlab.research.manager import (
    compare_research,
    export_research,
    list_research,
    replay_research,
    search_research,
    show_research,
)
from quantlab.research.neutralization import exposure_availability, neutralize
from quantlab.research.panel import ResearchPanel, load_research_panel
from quantlab.research.quantile import QuantileConfig, quantile_analysis
from quantlab.research.robustness import (
    deflated_sharpe_ratio,
    fdr_adjust,
    purged_splits,
)
from quantlab.research.stability import StabilityConfig, stability_analysis
from quantlab.research.turnover import (
    TurnoverConfig,
    compare_rebalance_frequencies,
    rebalance_rows_for_dates,
    turnover_analysis,
)

__all__ = [
    "IcConfig",
    "CorrelationConfig",
    "DEFAULT_HORIZONS",
    "DecayConfig",
    "ExtremeConfig",
    "FactorAnalysisConfig",
    "FactorAnalysisResult",
    "FactorDefinition",
    "FactorRegistry",
    "FactorSpecConfig",
    "FactorStore",
    "FactorWindowConfig",
    "ForwardReturnCalculator",
    "ForwardReturnConfig",
    "NeutralizationUnavailableError",
    "PreprocessConfig",
    "PreprocessResult",
    "QuantileConfig",
    "RETURN_MODES",
    "ResearchConfig",
    "ResearchPanel",
    "SAMPLES",
    "StabilityConfig",
    "TurnoverConfig",
    "analyze_ic",
    "benjamini_hochberg",
    "block_bootstrap_ci",
    "compare_rebalance_frequencies",
    "compare_research",
    "correlation_analysis",
    "cross_sectional_ic",
    "decay_analysis",
    "deflated_sharpe_ratio",
    "exposure_availability",
    "export_research",
    "extreme_analysis",
    "factor_cache_key",
    "fdr_adjust",
    "get_default_registry",
    "list_research",
    "load_research_config",
    "load_research_panel",
    "newey_west_tstat",
    "neutralize",
    "non_overlap_tstat",
    "orthogonalize_rows",
    "pearson_rows",
    "preprocess_panel",
    "purged_splits",
    "quantile_analysis",
    "rank_rows",
    "rebalance_rows_for_dates",
    "replay_research",
    "research_config_from_mapping",
    "run_factor_analysis",
    "run_research",
    "search_research",
    "show_research",
    "spearman_rows",
    "stability_analysis",
    "summarize_ic",
    "turnover_analysis",
]
