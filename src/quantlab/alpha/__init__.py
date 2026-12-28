"""Multi-factor alpha model layer: datasets, selection, combiners, ML, evaluation."""

from quantlab.alpha.base import (
    AlphaDataset,
    AlphaModel,
    AlphaSignal,
    FactorCombiner,
    FactorSelectorConfig,
    FactorSelectorResult,
)
from quantlab.alpha.combination import COMBINER_REGISTRY
from quantlab.alpha.selection import FactorSelector, factor_family
from quantlab.alpha.weighting import compute_ic_weights_as_of

__all__ = [
    "COMBINER_REGISTRY",
    "AlphaDataset",
    "AlphaModel",
    "AlphaSignal",
    "FactorCombiner",
    "FactorSelector",
    "FactorSelectorConfig",
    "FactorSelectorResult",
    "compute_ic_weights_as_of",
    "factor_family",
]
