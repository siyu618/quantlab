"""Portfolio optimization methods with explicit constraints and diagnostics."""

from quantlab.optimization.base import (
    OptimizationProblem,
    OptimizationResult,
    PortfolioConstraints,
    PortfolioOptimizer,
    check_constraints,
    resolve_fallback,
)
from quantlab.optimization.cost_model import TransactionCostModel
from quantlab.optimization.equal_weight import (
    AlphaRankWeightOptimizer,
    EqualWeightOptimizer,
    InverseVolatilityOptimizer,
)
from quantlab.optimization.mean_variance import (
    MeanVarianceOptimizer,
    RiskConstrainedAlphaOptimizer,
)
from quantlab.optimization.minimum_variance import MinimumVarianceOptimizer
from quantlab.optimization.risk_parity import RiskParityOptimizer
from quantlab.optimization.turnover import TransactionCostAwareOptimizer

OPTIMIZER_REGISTRY: dict[str, type[PortfolioOptimizer]] = {
    "equal_weight": EqualWeightOptimizer,
    "alpha_rank_weight": AlphaRankWeightOptimizer,
    "inverse_volatility": InverseVolatilityOptimizer,
    "minimum_variance": MinimumVarianceOptimizer,
    "mean_variance": MeanVarianceOptimizer,
    "risk_parity": RiskParityOptimizer,
    "risk_constrained_alpha": RiskConstrainedAlphaOptimizer,
    "transaction_cost_aware": TransactionCostAwareOptimizer,
}
__all__ = [
    "OPTIMIZER_REGISTRY",
    "AlphaRankWeightOptimizer",
    "EqualWeightOptimizer",
    "InverseVolatilityOptimizer",
    "MeanVarianceOptimizer",
    "MinimumVarianceOptimizer",
    "OptimizationProblem",
    "OptimizationResult",
    "PortfolioConstraints",
    "PortfolioOptimizer",
    "RiskConstrainedAlphaOptimizer",
    "RiskParityOptimizer",
    "TransactionCostAwareOptimizer",
    "TransactionCostModel",
    "check_constraints",
    "resolve_fallback",
]
