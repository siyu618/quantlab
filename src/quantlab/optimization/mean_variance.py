"""Mean-variance and risk-constrained alpha optimizers."""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import (
    OptimizationProblem,
    OptimizationResult,
    PortfolioOptimizer,
    resolve_fallback,
)
from quantlab.optimization.solver import solve_portfolio


def standardize_alpha(alpha: np.ndarray) -> tuple[np.ndarray, dict[str, float | None]]:
    """Cross-sectional winsorized z-score of alpha scores (never raw returns)."""
    a = np.asarray(alpha, dtype=np.float64)
    ok = np.isfinite(a)
    out = np.zeros(len(a), dtype=np.float64)
    if ok.sum() < 2:
        return out, {"mean": None, "std": None, "n_finite": int(ok.sum())}
    v = a[ok]
    lo, hi = np.quantile(v, [0.005, 0.995])
    vw = np.clip(v, lo, hi)
    mu = float(vw.mean())
    sd = float(vw.std(ddof=0))
    if sd > 1e-12:
        out[ok] = np.clip((vw - mu) / sd, -3.0, 3.0)
    return out, {"mean": mu, "std": sd, "n_finite": int(ok.sum())}


def _sigma_w(problem: OptimizationProblem, w: np.ndarray) -> np.ndarray:
    fc = problem.forecast
    return fc.exposures @ (fc.factor_cov @ (fc.exposures.T @ w)) + fc.specific_var * w


class MeanVarianceOptimizer(PortfolioOptimizer):
    name = "mean_variance"

    def __init__(self, max_candidates: int | None = None) -> None:
        self.max_candidates = max_candidates

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        fc = problem.forecast
        a_std, a_diag = standardize_alpha(problem.alpha)
        lam = float(problem.risk_aversion)

        def obj(w: np.ndarray) -> float:
            return float(-(a_std @ w - lam * fc.portfolio_variance(w)))

        def grad(w: np.ndarray) -> np.ndarray:
            return -(a_std - 2.0 * lam * _sigma_w(problem, w))

        return solve_portfolio(
            self.name,
            problem,
            obj,
            grad,
            require_full_investment=True,
            max_candidates=self.max_candidates,
            diagnostics={
                "objective": "maximize alpha_std' w - lambda_risk * w' Sigma w",
                "alpha_standardization": a_diag,
                "alpha_units": "cross-sectional winsorized z-score per rebalance",
                "risk_aversion": lam,
                "time_scale_note": "alpha is in standardized cross-sectional score units; risk is annualized variance; lambda_risk is a preference parameter, not an expected-return calibration.",
            },
        )


class RiskConstrainedAlphaOptimizer(PortfolioOptimizer):
    name = "risk_constrained_alpha"

    def __init__(self, max_candidates: int | None = None) -> None:
        self.max_candidates = max_candidates

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        c = problem.constraints
        if c.max_portfolio_vol is None and c.max_tracking_error is None:
            return resolve_fallback(
                self.name,
                problem,
                ["risk_constrained_alpha_requires_max_portfolio_vol_or_max_tracking_error"],
            )
        fc = problem.forecast
        a_std, a_diag = standardize_alpha(problem.alpha)
        tiny_risk = 1e-4  # optional tie-breaker; primary objective is alpha under risk caps

        def obj(w: np.ndarray) -> float:
            return float(-(a_std @ w - tiny_risk * fc.portfolio_variance(w)))

        def grad(w: np.ndarray) -> np.ndarray:
            return -(a_std - 2.0 * tiny_risk * _sigma_w(problem, w))

        return solve_portfolio(
            self.name,
            problem,
            obj,
            grad,
            require_full_investment=True,
            max_candidates=self.max_candidates,
            diagnostics={
                "objective": "maximize alpha_std' w subject to vol/tracking-error/style/industry constraints",
                "alpha_standardization": a_diag,
                "max_portfolio_vol": c.max_portfolio_vol,
                "max_tracking_error": c.max_tracking_error,
            },
        )
