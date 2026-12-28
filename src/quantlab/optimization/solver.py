"""SciPy SLSQP wrapper with active-variable mapping and constraint builders."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import minimize

from quantlab.optimization.base import (
    OptimizationProblem,
    infeasibility_precheck,
    resolve_fallback,
)


@dataclass
class SolverOutcome:
    success: bool
    x: np.ndarray
    weights: np.ndarray
    message: str
    nit: int
    fun: float | None


def build_mapper(problem: OptimizationProblem):
    """Return (active_indices, fixed_weights, x_to_w)."""
    fixed = problem.effective_frozen().copy()
    active = np.flatnonzero(fixed <= 0)

    def x_to_w(x: np.ndarray) -> np.ndarray:
        w = fixed.copy()
        w[active] = x
        return w

    return active, fixed, x_to_w


def linear_ineq_from_rows(rows: np.ndarray, ub: np.ndarray) -> tuple[Callable, Callable]:
    """A @ w <= ub evaluated on full weights; used with x_to_w."""
    a = np.asarray(rows, dtype=np.float64)
    b = np.asarray(ub, dtype=np.float64)

    def fun(x: np.ndarray, mapper: Any) -> np.ndarray:
        w = mapper(x)
        return a @ w - b

    def jac(x: np.ndarray, active: np.ndarray) -> np.ndarray:
        return a[:, active]

    return fun, jac


def solve_slsqp(
    objective: Callable[[np.ndarray], float],
    jac: Callable[[np.ndarray], np.ndarray] | None,
    x0: np.ndarray,
    bounds: list[tuple[float, float]],
    constraints: list[dict[str, Any]],
    *,
    maxiter: int = 400,
    ftol: float = 1e-10,
) -> dict[str, Any]:
    res = minimize(
        objective,
        np.asarray(x0, dtype=np.float64),
        jac=jac,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"maxiter": int(maxiter), "ftol": float(ftol), "disp": False},
    )
    return {
        "success": bool(res.success),
        "x": np.asarray(res.x, dtype=np.float64),
        "message": str(res.message),
        "nit": int(getattr(res, "nit", 0)),
        "fun": float(res.fun) if res.fun is not None and np.isfinite(res.fun) else None,
    }


def solve_portfolio(
    optimizer_name: str,
    problem: OptimizationProblem,
    objective_full: Callable[[np.ndarray], float],
    grad_full: Callable[[np.ndarray], np.ndarray] | None,
    *,
    require_full_investment: bool = True,
    extra_constraints: list[Callable[[np.ndarray, np.ndarray], dict[str, Any]]] | None = None,
    x0_override: np.ndarray | None = None,
    maxiter: int = 400,
    max_candidates: int | None = None,
    diagnostics: dict[str, Any] | None = None,
    bounds_override: list[tuple[float, float]] | None = None,
) -> Any:
    """Generic solver invocation with prechecks, constraints and fallback."""
    from quantlab.optimization.base import OptimizationResult, check_constraints

    c = problem.constraints
    reasons = infeasibility_precheck(problem, require_full_investment=require_full_investment)
    if reasons:
        return resolve_fallback(optimizer_name, problem, reasons)

    n = len(problem.symbols)
    active, fixed, _mapper = build_mapper(problem)

    def x_to_w(x: np.ndarray) -> np.ndarray:
        w = fixed.copy()
        w[active] = x
        return w

    if len(active) == 0:
        # nothing to optimize: return frozen weights
        w = fixed.copy()
        chk = check_constraints(problem, w)
        if not chk["satisfied"]:
            return resolve_fallback(optimizer_name, problem, chk["violations"])
        return OptimizationResult(
            method=optimizer_name,
            status="optimal",
            symbols=list(problem.symbols),
            weights=w,
            diagnostics=diagnostics or {},
            constraint_check=chk,
        )

    # Non-convex cardinality heuristic: preselect top alpha candidates when
    # max_positions limits the active set (frozen names excluded from count).
    n_frozen = int((fixed > 0).sum())
    if c.max_positions is not None:
        allowed_active = max(0, int(c.max_positions) - n_frozen)
        if len(active) > allowed_active:
            alpha_a = np.nan_to_num(problem.alpha[active], nan=-1e18)
            order = np.argsort(-alpha_a, kind="mergesort")
            keep = active[order[:allowed_active]]
            drop = np.setdiff1d(active, keep)
            fixed = fixed.copy()
            fixed[drop] = 0.0
            active = keep

            def x_to_w(x: np.ndarray) -> np.ndarray:
                w = fixed.copy()
                w[active] = x
                return w

            diagnostics = dict(diagnostics or {})
            diagnostics["cardinality_heuristic"] = "preselected top (max_positions - frozen) by alpha"
    if max_candidates is not None and len(active) > int(max_candidates):
        alpha_a = np.nan_to_num(problem.alpha[active], nan=-1e18)
        order = np.argsort(-alpha_a, kind="mergesort")
        keep = active[order[: int(max_candidates)]]
        drop = np.setdiff1d(active, keep)
        fixed = fixed.copy()
        fixed[drop] = 0.0
        active = keep

        def x_to_w(x: np.ndarray) -> np.ndarray:
            w = fixed.copy()
            w[active] = x
            return w

        diagnostics = dict(diagnostics or {})
        diagnostics["candidate_limit"] = f"preselected top {int(max_candidates)} active candidates by alpha"

    caps = problem.liquidity_weight_caps()
    budget = problem.investable_budget
    frozen_sum = float(fixed.sum())
    remaining = max(0.0, budget - frozen_sum)
    base_lo = np.zeros(len(active)) if c.long_only else -caps[active]
    lo = np.maximum(base_lo, c.min_weight)
    hi = np.maximum(caps[active], lo)
    if bounds_override is not None:
        bounds = bounds_override
    else:
        bounds = [(float(lo[i]), float(hi[i])) for i in range(len(active))]

    # initial point: previous active weights clipped into bounds, else equal weight
    if x0_override is not None:
        x0 = x0_override.copy()
    else:
        x0 = np.asarray(problem.prev_weights, dtype=np.float64)[active].copy()
        if x0.sum() <= 0:
            x0 = np.full(len(active), remaining / len(active) if len(active) else 0.0)
        else:
            # clip to bounds and rescale roughly to remaining budget
            x0 = np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds])
            s = float(x0.sum())
            if s > 0 and remaining > 0:
                x0 = x0 * min(remaining / s, 1.0)
        # ensure a feasible sum start if full investment required
        if require_full_investment:
            x0 = _project_to_budget_and_bounds(x0, remaining, bounds)
        else:
            x0 = np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds])

    def obj(x: np.ndarray) -> float:
        return float(objective_full(x_to_w(x)))

    def jac(x: np.ndarray) -> np.ndarray:
        if grad_full is None:
            eps = 1e-7
            g = np.zeros_like(x)
            f0 = obj(x)
            for i in range(len(x)):
                xp = x.copy()
                xp[i] += eps
                g[i] = (obj(xp) - f0) / eps
            return g
        return np.asarray(grad_full(x_to_w(x)), dtype=np.float64)[active]

    constraints: list[dict[str, Any]] = []
    if require_full_investment:
        constraints.append(
            {
                "type": "eq",
                "fun": lambda x: float(x_to_w(x).sum() - budget),
                "jac": lambda x: np.ones(len(active), dtype=np.float64),
            }
        )
    else:
        constraints.append(
            {
                "type": "ineq",
                "fun": lambda x: float(budget - x_to_w(x).sum()),
                "jac": lambda x: -np.ones(len(active), dtype=np.float64),
            }
        )
    # frozen weight cap check in total budget
    if c.max_industry_weight is not None and len(problem.forecast.industry_names):
        ind_cols = [
            j
            for j, name in enumerate(problem.forecast.factor_names)
            if name.startswith("industry:")
        ]
        X_ind = problem.forecast.exposures[:, ind_cols]
        for j, _name in enumerate(problem.forecast.industry_names):
            row = X_ind[:, j]
            fixed_contrib = float(np.dot(fixed, row))
            lim = float(c.max_industry_weight) - fixed_contrib
            a = row[active]

            def _make_ind(a_vec: np.ndarray, lim_v: float):
                return {
                    "type": "ineq",
                    "fun": lambda x, a_vec=a_vec, lim_v=lim_v: float(lim_v - a_vec @ x),
                    "jac": lambda x, a_vec=a_vec: -a_vec,
                }

            constraints.append(_make_ind(a, lim))
    if c.max_industry_deviation is not None and problem.benchmark_weights is not None and len(problem.forecast.industry_names):
        bench = np.asarray(problem.benchmark_weights, dtype=np.float64)
        ind_cols = [
            j
            for j, name in enumerate(problem.forecast.factor_names)
            if name.startswith("industry:")
        ]
        X_ind = problem.forecast.exposures[:, ind_cols]
        b_ind = bench @ X_ind
        for j, _name in enumerate(problem.forecast.industry_names):
            row = X_ind[:, j]
            base = float(np.dot(fixed, row)) - float(b_ind[j])
            a = row[active]
            lim = float(c.max_industry_deviation)
            for sign in (1.0, -1.0):
                def _make_dev(a_vec, base_v, lim_v, sgn):
                    return {
                        "type": "ineq",
                        "fun": lambda x, a_vec=a_vec, base_v=base_v, lim_v=lim_v, sgn=sgn: float(
                            lim_v - sgn * (base_v + a_vec @ x)
                        ),
                        "jac": lambda x, a_vec=a_vec, sgn=sgn: -sgn * a_vec,
                    }
                constraints.append(_make_dev(a, base, lim, sign))
    if c.max_style_exposure:
        fe_names = list(problem.forecast.factor_names)
        for name, limit in c.max_style_exposure.items():
            fname = name if name in fe_names else f"style:{name}"
            if fname not in fe_names:
                continue
            j = fe_names.index(fname)
            row = problem.forecast.exposures[:, j]
            base = float(np.dot(fixed, row))
            a = row[active]
            for sign in (1.0, -1.0):
                def _make_style(a_vec, base_v, lim_v, sgn):
                    return {
                        "type": "ineq",
                        "fun": lambda x, a_vec=a_vec, base_v=base_v, lim_v=lim_v, sgn=sgn: float(
                            lim_v - sgn * (base_v + a_vec @ x)
                        ),
                        "jac": lambda x, a_vec=a_vec, sgn=sgn: -sgn * a_vec,
                    }
                constraints.append(_make_style(a, base, float(limit), sign))
    if c.max_portfolio_vol is not None:
        F = problem.forecast.factor_cov
        X = problem.forecast.exposures
        D = problem.forecast.specific_var
        cap_var = float(c.max_portfolio_vol) ** 2
        def _vol_fun(x):
            w = x_to_w(x)
            var = problem.forecast.portfolio_variance(w)
            return float(cap_var - var)
        def _vol_jac(x):
            w = x_to_w(x)
            sigma_w = X @ (F @ (X.T @ w)) + D * w
            return -2.0 * sigma_w[active]
        constraints.append({"type": "ineq", "fun": _vol_fun, "jac": _vol_jac})
    if c.max_tracking_error is not None and problem.benchmark_weights is not None:
        F = problem.forecast.factor_cov
        X = problem.forecast.exposures
        D = problem.forecast.specific_var
        bench = np.asarray(problem.benchmark_weights, dtype=np.float64)
        cap_var = float(c.max_tracking_error) ** 2
        def _te_fun(x):
            w = x_to_w(x)
            a = w - bench
            var = float((X.T @ a) @ F @ (X.T @ a) + np.dot(a * a, D))
            return float(cap_var - var)
        def _te_jac(x):
            w = x_to_w(x)
            a = w - bench
            sigma_a = X @ (F @ (X.T @ a)) + D * a
            return -2.0 * sigma_a[active]
        constraints.append({"type": "ineq", "fun": _te_fun, "jac": _te_jac})
    if c.max_turnover is not None:
        prev = np.asarray(problem.prev_weights, dtype=np.float64)
        eps = 1e-9
        rhs = float(c.max_turnover) * 2.0 - 2.0 * eps * n
        def _to_fun(x):
            w = x_to_w(x)
            d = w - prev
            return float(rhs - np.sqrt(d * d + eps * eps).sum())
        def _to_jac(x):
            w = x_to_w(x)
            d = w - prev
            return -d[active] / np.sqrt(d[active] * d[active] + eps * eps)
        constraints.append({"type": "ineq", "fun": _to_fun, "jac": _to_jac})
    if extra_constraints:
        for ec in extra_constraints:
            constraints.append(ec(x_to_w, active))

    res = solve_slsqp(obj, jac, x0, bounds, constraints, maxiter=maxiter)
    w = x_to_w(res["x"])
    diag = dict(diagnostics or {})
    diag["solver"] = {
        "name": "SLSQP",
        "success": res["success"],
        "message": res["message"],
        "nit": res["nit"],
        "objective": res["fun"],
        "n_active_candidates": int(len(active)),
        "bounds_lo_mean": float(np.mean([b[0] for b in bounds])) if bounds else None,
        "bounds_hi_mean": float(np.mean([b[1] for b in bounds])) if bounds else None,
    }
    chk = check_constraints(problem, w, require_full_investment=require_full_investment)
    if not res["success"] or not chk["satisfied"]:
        reasons2 = list(chk["violations"])
        if not res["success"]:
            reasons2.append(f"solver_failed:{res['message']}")
        return resolve_fallback(optimizer_name, problem, reasons2, objective=res["fun"])
    return OptimizationResult(
        method=optimizer_name,
        status="optimal",
        symbols=list(problem.symbols),
        weights=w,
        diagnostics=diag,
        infeasibility_reasons=[],
        fallback_used=False,
        objective=res["fun"],
        constraint_check=chk,
    )


def _project_to_budget_and_bounds(
    x: np.ndarray,
    budget: float,
    bounds: list[tuple[float, float]],
) -> np.ndarray:
    """Simple water-fill projection to sum=budget within bounds (best effort)."""
    if len(x) == 0:
        return x
    lo = np.array([b[0] for b in bounds], dtype=np.float64)
    hi = np.array([b[1] for b in bounds], dtype=np.float64)
    x = np.clip(x, lo, hi)
    if budget <= 0:
        return np.zeros_like(x)
    for _ in range(50):
        s = float(x.sum())
        if abs(s - budget) < 1e-9:
            break
        diff = budget - s
        if diff > 0:
            free = x < hi - 1e-12
            if not free.any():
                break
            add = diff / int(free.sum())
            x[free] = np.minimum(hi[free], x[free] + add)
        else:
            free = x > lo + 1e-12
            if not free.any():
                break
            sub = (-diff) / int(free.sum())
            x[free] = np.maximum(lo[free], x[free] - sub)
    return x
