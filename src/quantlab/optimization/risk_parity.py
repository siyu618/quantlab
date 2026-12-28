"""Risk parity (equal risk contribution) optimizer via convex log-barrier."""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import OptimizationProblem, OptimizationResult, PortfolioOptimizer
from quantlab.optimization.solver import solve_portfolio


class RiskParityOptimizer(PortfolioOptimizer):
    name = "risk_parity"

    def __init__(self, max_candidates: int | None = None, floor: float = 1e-4) -> None:
        self.max_candidates = max_candidates
        self.floor = float(floor)

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        fc = problem.forecast
        n = len(problem.symbols)
        frozen = problem.effective_frozen()
        active = np.flatnonzero(frozen <= 0)
        if len(active) == 0:
            return self._finalize(problem, frozen.copy())
        # risk parity applies to the active sleeve; frozen holdings enter total risk
        b = np.full(n, 1.0 / max(len(active), 1), dtype=np.float64)
        b[frozen > 0] = 0.0
        floor = self.floor

        def obj(w: np.ndarray) -> float:
            var = fc.portfolio_variance(w)
            wa = np.maximum(w[active], 1e-12)
            return float(0.5 * var - float(np.sum(b[active] * np.log(wa))))

        def grad(w: np.ndarray) -> np.ndarray:
            fc_sigma = fc.exposures @ (fc.factor_cov @ (fc.exposures.T @ w)) + fc.specific_var * w
            g = fc_sigma.copy()
            wa = np.maximum(w[active], 1e-12)
            g[active] -= b[active] / wa
            return g

        # replace bounds with floor for active names via constraints? use lower bound floor
        from quantlab.optimization.solver import _project_to_budget_and_bounds

        # call generic solver; provide x0 equal active to avoid zero-log issues
        budget = problem.investable_budget
        rem = max(0.0, budget - float(frozen.sum()))
        x0_full = problem.prev_weights.copy() if problem.prev_weights is not None else np.zeros(n)
        if x0_full[active].sum() <= 0:
            x0_full[active] = rem / max(len(active), 1)
        else:
            s = x0_full[active].sum()
            if s > 0:
                x0_full[active] = x0_full[active] / s * rem
        caps = problem.liquidity_weight_caps()
        # ensure initial weights above floor inside caps
        lb = np.maximum(np.full(n, problem.constraints.min_weight, dtype=np.float64), floor)
        bounds = []
        for idx in active:
            hi = max(float(caps[idx]), float(lb[idx]))
            bounds.append((float(min(lb[idx], hi)), float(hi)))
        x0 = x0_full[active].copy()
        x0 = _project_to_budget_and_bounds(
            x0, rem, [(float(max(lb[i], 0.0)), float(caps[idx])) for i, idx in enumerate(active)]
        )
        # enforce floor start
        x0 = np.maximum(x0, [bnd[0] for bnd in bounds])
        # project again to budget
        x0 = _project_to_budget_and_bounds(x0, rem, bounds)
        # solve with custom bounds: temporarily use solver but bounds_override supported
        return solve_portfolio(
            self.name,
            problem,
            obj,
            grad,
            require_full_investment=True,
            max_candidates=self.max_candidates,
            x0_override=x0,
            bounds_override=bounds,
            diagnostics={
                "objective": "0.5 w' Sigma w - (1/n_active) sum log(w_i) (equal risk contribution)",
                "risk_parity_floor": floor,
                "note": "Log-barrier solution yields equal marginal risk contributions; frozen holdings are included in total risk but not in the log barrier.",
            },
        )
