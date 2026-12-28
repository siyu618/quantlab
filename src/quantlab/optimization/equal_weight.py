"""Equal-weight, alpha-rank-weight and inverse-volatility optimizers."""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import (
    OptimizationProblem,
    OptimizationResult,
    PortfolioOptimizer,
    infeasibility_precheck,
    resolve_fallback,
)


def _waterfill_bounded(raw: np.ndarray, budget: float, caps: np.ndarray, floors: np.ndarray) -> np.ndarray:
    """Scale positive raw weights to sum<=budget respecting caps/floors (best effort)."""
    n = len(raw)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    caps = np.maximum(caps, 0.0)
    floors = np.maximum(floors, 0.0)
    raw = np.where(np.isfinite(raw) & (raw > 0), raw, 0.0)
    w = floors.copy() if raw.sum() <= 0 else raw / raw.sum() * budget
    # start at floors, distribute remaining budget proportional to raw
    for _ in range(100):
        w = np.clip(w, floors, caps)
        s = float(w.sum())
        diff = budget - s
        if abs(diff) < 1e-10:
            break
        if diff > 0:
            room = caps - w
            if room.sum() <= 1e-12:
                break
            # distribute proportional to room (or raw if raw>0)
            weights = room * np.where(raw > 0, raw, 1e-12)
            w = np.minimum(caps, w + diff * weights / weights.sum())
        else:
            free = w - floors
            if free.sum() <= 1e-12:
                break
            w = np.maximum(floors, w - (-diff) * free / free.sum())
    return w


def _rank_weights(alpha: np.ndarray, n: int) -> np.ndarray:
    """Select top-n by alpha and return rank scores (n..1)."""
    a = np.nan_to_num(np.asarray(alpha, dtype=np.float64), nan=-1e18)
    order = np.argsort(-a, kind="mergesort")
    sel = order[: min(int(n), len(order))]
    scores = np.zeros(len(alpha), dtype=np.float64)
    for rank_i, idx in enumerate(sel):
        scores[idx] = float(len(sel) - rank_i)
    return scores


class EqualWeightOptimizer(PortfolioOptimizer):
    name = "equal_weight"

    def __init__(self, top_n: int | None = None) -> None:
        self.top_n = top_n

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        reasons = infeasibility_precheck(problem, require_full_investment=False)
        if reasons:
            return resolve_fallback(self.name, problem, reasons)
        c = problem.constraints
        fixed = problem.effective_frozen()
        budget = problem.investable_budget
        remaining = max(0.0, budget - float(fixed.sum()))
        active = np.flatnonzero(fixed <= 0)
        if len(active) == 0:
            w = fixed.copy()
            return self._finalize(problem, w, diagnostics={"note": "all positions frozen"})
        k = self.top_n if self.top_n is not None else c.max_positions
        if k is None:
            k = len(active)
        k = min(int(k), len(active))
        if c.max_positions is not None:
            k = min(k, int(c.max_positions))
        alpha = np.nan_to_num(problem.alpha[active], nan=-1e18)
        order = np.argsort(-alpha, kind="mergesort")[:k]
        sel = active[order]
        w = fixed.copy()
        caps = problem.liquidity_weight_caps()[sel]
        floors = np.full(len(sel), c.min_weight, dtype=np.float64)
        ww = _waterfill_bounded(np.ones(len(sel)), remaining, caps, floors)
        w[sel] = ww
        diag = {
            "top_n": int(k),
            "selected": [problem.symbols[i] for i in sel],
            "note": "equal weight among top alpha candidates subject to max weight/liquidity caps (residual cash retained)",
        }
        return self._finalize(problem, w, diagnostics=diag, require_full_investment=False)


class AlphaRankWeightOptimizer(PortfolioOptimizer):
    name = "alpha_rank_weight"

    def __init__(self, top_n: int | None = None) -> None:
        self.top_n = top_n

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        reasons = infeasibility_precheck(problem, require_full_investment=False)
        if reasons:
            return resolve_fallback(self.name, problem, reasons)
        c = problem.constraints
        fixed = problem.effective_frozen()
        budget = problem.investable_budget
        remaining = max(0.0, budget - float(fixed.sum()))
        active = np.flatnonzero(fixed <= 0)
        if len(active) == 0:
            return self._finalize(problem, fixed.copy())
        k = self.top_n if self.top_n is not None else c.max_positions
        if k is None:
            k = len(active)
        k = min(int(k), len(active))
        if c.max_positions is not None:
            k = min(k, int(c.max_positions))
        alpha = np.nan_to_num(problem.alpha[active], nan=-1e18)
        order = np.argsort(-alpha, kind="mergesort")[:k]
        sel = active[order]
        scores = np.arange(len(sel), 0, -1, dtype=np.float64)
        w = fixed.copy()
        caps = problem.liquidity_weight_caps()[sel]
        floors = np.full(len(sel), c.min_weight, dtype=np.float64)
        ww = _waterfill_bounded(scores, remaining, caps, floors)
        w[sel] = ww
        return self._finalize(
            problem,
            w,
            diagnostics={
                "top_n": int(k),
                "weighting": "linear alpha rank (top rank highest)",
                "selected": [problem.symbols[i] for i in sel],
            },
            require_full_investment=False,
        )


class InverseVolatilityOptimizer(PortfolioOptimizer):
    name = "inverse_volatility"

    def __init__(self, top_n: int | None = None) -> None:
        self.top_n = top_n

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        reasons = infeasibility_precheck(problem, require_full_investment=False)
        if reasons:
            return resolve_fallback(self.name, problem, reasons)
        c = problem.constraints
        fixed = problem.effective_frozen()
        budget = problem.investable_budget
        remaining = max(0.0, budget - float(fixed.sum()))
        active = np.flatnonzero(fixed <= 0)
        if len(active) == 0:
            return self._finalize(problem, fixed.copy())
        k = self.top_n if self.top_n is not None else c.max_positions
        if k is None:
            k = len(active)
        k = min(int(k), len(active))
        if c.max_positions is not None:
            k = min(k, int(c.max_positions))
        alpha = np.nan_to_num(problem.alpha[active], nan=-1e18)
        order = np.argsort(-alpha, kind="mergesort")[:k]
        sel = active[order]
        fc = problem.forecast
        X = fc.exposures[sel]
        diag_var = np.einsum("ij,jk,ik->i", X, fc.factor_cov, X) + fc.specific_var[sel]
        vol = np.sqrt(np.maximum(diag_var, 1e-12))
        if problem.asset_vol is not None:
            vol = np.maximum(np.asarray(problem.asset_vol, dtype=np.float64)[sel], 1e-6)
        inv = 1.0 / np.maximum(vol, 1e-6)
        w = fixed.copy()
        caps = problem.liquidity_weight_caps()[sel]
        floors = np.full(len(sel), c.min_weight, dtype=np.float64)
        ww = _waterfill_bounded(inv, remaining, caps, floors)
        w[sel] = ww
        return self._finalize(
            problem,
            w,
            diagnostics={
                "top_n": int(k),
                "weighting": "inverse forecast total volatility",
                "selected": [problem.symbols[i] for i in sel],
                "mean_selected_vol": float(vol.mean()),
            },
            require_full_investment=False,
        )
