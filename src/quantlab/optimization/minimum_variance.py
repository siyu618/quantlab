"""Minimum-variance portfolio optimizer (low-rank risk operators)."""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import OptimizationProblem, OptimizationResult, PortfolioOptimizer
from quantlab.optimization.solver import solve_portfolio


def _sigma_w(problem: OptimizationProblem, w: np.ndarray) -> np.ndarray:
    fc = problem.forecast
    return fc.exposures @ (fc.factor_cov @ (fc.exposures.T @ w)) + fc.specific_var * w


class MinimumVarianceOptimizer(PortfolioOptimizer):
    name = "minimum_variance"

    def __init__(self, max_candidates: int | None = None) -> None:
        self.max_candidates = max_candidates

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        fc = problem.forecast

        def obj(w: np.ndarray) -> float:
            return fc.portfolio_variance(w)

        def grad(w: np.ndarray) -> np.ndarray:
            return 2.0 * _sigma_w(problem, w)

        return solve_portfolio(
            self.name,
            problem,
            obj,
            grad,
            require_full_investment=True,
            max_candidates=self.max_candidates,
            diagnostics={"objective": "minimize w' Sigma w (annual variance)"},
        )
