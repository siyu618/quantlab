"""Risk parity (equal risk contribution) via convex log-barrier + rescaling.

The homogeneous problem ``min 0.5 w' Sigma w - sum_i (1/n) log(w_i)`` has the
equal-risk-contribution solution at its optimum (free scaling).  We solve it
over active (non-frozen) assets, rescale to the investable budget, then apply
weight/liquidity caps with a water-fill heuristic (documented approximation
when caps bind) and verify all constraints explicitly.
"""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import (
    OptimizationProblem,
    OptimizationResult,
    PortfolioOptimizer,
    check_constraints,
    infeasibility_precheck,
    resolve_fallback,
)
from quantlab.optimization.equal_weight import _waterfill_bounded
from quantlab.optimization.solver import solve_slsqp


class RiskParityOptimizer(PortfolioOptimizer):
    name = "risk_parity"

    def __init__(self, max_candidates: int | None = None, floor: float = 1e-4) -> None:
        self.max_candidates = max_candidates
        self.floor = float(floor)

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        reasons = infeasibility_precheck(problem, require_full_investment=True)
        if reasons:
            return resolve_fallback(self.name, problem, reasons)
        fc = problem.forecast
        n = len(problem.symbols)
        frozen = problem.effective_frozen()
        active = np.flatnonzero(frozen <= 0)
        n_frozen = int((frozen > 0).sum())
        # non-convex position-count heuristic: preselect top alpha when the
        # active set plus frozen holdings would exceed max_positions
        if problem.constraints.max_positions is not None:
            allowed_active = max(0, int(problem.constraints.max_positions) - n_frozen)
            if len(active) > allowed_active:
                alpha_a = np.nan_to_num(problem.alpha[active], nan=-1e18)
                order = np.argsort(-alpha_a, kind="mergesort")
                active = active[order[:allowed_active]]
        if len(active) == 0:
            w = frozen.copy()
            chk = check_constraints(problem, w, require_full_investment=True)
            if not chk["satisfied"]:
                return resolve_fallback(self.name, problem, chk["violations"])
            return OptimizationResult(
                method=self.name, status="optimal", symbols=list(problem.symbols),
                weights=w, diagnostics={"note": "all positions frozen"}, constraint_check=chk,
            )
        b = np.zeros(n, dtype=np.float64)
        b[active] = 1.0 / len(active)
        floor = self.floor

        def obj(x: np.ndarray) -> float:
            w = frozen.copy()
            w[active] = x
            var = fc.portfolio_variance(w)
            xa = np.maximum(x, 1e-12)
            return float(0.5 * var - np.sum(b[active] * np.log(xa)))

        def grad(x: np.ndarray) -> np.ndarray:
            w = frozen.copy()
            w[active] = x
            sigma_w = fc.exposures @ (fc.factor_cov @ (fc.exposures.T @ w)) + fc.specific_var * w
            g = sigma_w[active] - b[active] / np.maximum(x, 1e-12)
            return g

        budget = problem.investable_budget
        remaining = max(0.0, budget - float(frozen.sum()))
        x0 = np.full(len(active), remaining / max(len(active), 1), dtype=np.float64)
        bounds = [(floor, None) for _ in active]
        res = solve_slsqp(obj, grad, x0, bounds, [], maxiter=400, ftol=1e-12)
        x = np.maximum(res["x"], floor)
        # rescale active sleeve to remaining budget
        s = float(x.sum())
        if s <= 0:
            return resolve_fallback(self.name, problem, ["risk_parity_degenerate_weights"], objective=res.get("fun"))
        x = x / s * remaining
        w = frozen.copy()
        caps = problem.liquidity_weight_caps()[active]
        floors = np.full(len(active), problem.constraints.min_weight, dtype=np.float64)
        w[active] = _waterfill_bounded(x, remaining, np.maximum(caps, floor), floors)
        chk = check_constraints(problem, w, require_full_investment=True)
        if not chk["satisfied"] or not res["success"]:
            reasons2 = list(chk["violations"])
            if not res["success"]:
                reasons2.append(f"solver_failed:{res['message']}")
            return resolve_fallback(self.name, problem, reasons2, objective=res.get("fun"))
        return OptimizationResult(
            method=self.name,
            status="optimal",
            symbols=list(problem.symbols),
            weights=w,
            diagnostics={
                "objective": "0.5 w' Sigma w - (1/n_active) sum log(w_i), then rescale to investable budget",
                "risk_parity_floor": floor,
                "solver": {"success": res["success"], "message": res["message"], "nit": res["nit"]},
                "caps_binding": bool(np.any(x > np.maximum(caps, floor) + 1e-9)),
                "note": "Equal risk contribution when caps are not binding; capped water-fill approximation when caps bind.",
            },
            objective=res.get("fun"),
            constraint_check=chk,
        )
