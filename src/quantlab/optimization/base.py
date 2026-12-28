"""Shared optimization types, constraints, diagnostics and fallback logic."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from quantlab.risk.factor_risk import RiskForecast

_EPS_POS = 1e-8


@dataclass
class PortfolioConstraints:
    long_only: bool = True
    min_weight: float = 0.0
    max_weight: float = 0.10
    max_industry_weight: float | None = None
    max_industry_deviation: float | None = None
    max_style_exposure: dict[str, float] = field(default_factory=dict)
    max_portfolio_vol: float | None = None
    max_tracking_error: float | None = None
    max_turnover: float | None = None  # one-way: 0.5 * sum|w - w_prev|
    min_positions: int = 0
    max_positions: int | None = None
    cash_reserve: float = 0.0
    liquidity_participation: float | None = None  # fraction of ADV allowed for the trade
    allow_fallback: bool = True
    fallback_method: str = "equal_weight"  # equal_weight | previous_weights | cash
    tolerance: float = 1e-6

    def validate(self) -> None:
        if self.min_weight < 0:
            raise ValueError("min_weight must be >= 0")
        if self.max_weight <= 0 or self.max_weight < self.min_weight:
            raise ValueError("max_weight must be >= min_weight > 0")
        if self.cash_reserve < 0 or self.cash_reserve >= 1:
            raise ValueError("cash_reserve must be in [0, 1)")
        if self.min_positions < 0:
            raise ValueError("min_positions must be >= 0")
        if self.max_positions is not None and self.max_positions < self.min_positions:
            raise ValueError("max_positions must be >= min_positions")
        if self.max_turnover is not None and self.max_turnover < 0:
            raise ValueError("max_turnover must be >= 0")
        for k, v in self.max_style_exposure.items():
            if v <= 0:
                raise ValueError(f"max_style_exposure[{k}] must be > 0")
        if self.max_industry_weight is not None and not (0 < self.max_industry_weight <= 1):
            raise ValueError("max_industry_weight must be in (0, 1]")
        if self.max_industry_deviation is not None and self.max_industry_deviation < 0:
            raise ValueError("max_industry_deviation must be >= 0")


@dataclass
class OptimizationProblem:
    symbols: list[str]
    alpha: np.ndarray  # higher is better; raw scores (calibrated inside optimizers)
    forecast: RiskForecast
    asset_vol: np.ndarray | None = None  # optional per-stock total vol override
    prev_weights: np.ndarray | None = None
    constraints: PortfolioConstraints = field(default_factory=PortfolioConstraints)
    frozen_weights: np.ndarray | None = None  # non-tradeable locked holdings
    tradeable_mask: np.ndarray | None = None
    adv20: np.ndarray | None = None  # CNY average daily amount
    capital: float = 1_000_000.0
    benchmark_weights: np.ndarray | None = None
    risk_aversion: float = 1.0
    turnover_aversion: float = 0.0
    cost_model: Any | None = None
    rebalance_days: float = 5.0

    def __post_init__(self) -> None:
        n = len(self.symbols)
        if self.forecast.n_assets != n:
            raise ValueError("forecast symbols must align with problem symbols")
        self.alpha = np.asarray(self.alpha, dtype=np.float64)
        if len(self.alpha) != n:
            raise ValueError("alpha length mismatch")
        if self.prev_weights is None:
            self.prev_weights = np.zeros(n, dtype=np.float64)
        else:
            self.prev_weights = np.asarray(self.prev_weights, dtype=np.float64)
        if self.frozen_weights is None:
            self.frozen_weights = np.zeros(n, dtype=np.float64)
        else:
            self.frozen_weights = np.asarray(self.frozen_weights, dtype=np.float64)
        if self.tradeable_mask is None:
            self.tradeable_mask = np.ones(n, dtype=bool)
        else:
            self.tradeable_mask = np.asarray(self.tradeable_mask, dtype=bool)
        self.constraints.validate()

    @property
    def investable_budget(self) -> float:
        return max(0.0, 1.0 - float(self.constraints.cash_reserve))

    def fixed_mask(self) -> np.ndarray:
        """Frozen positions and non-tradeable holdings are locked."""
        locked = (self.frozen_weights > 0) | (self.prev_weights > 0) & (~self.tradeable_mask)
        return locked & (self.frozen_weights > 0) | ((~self.tradeable_mask) & (self.prev_weights > 0))

    def effective_frozen(self) -> np.ndarray:
        """Frozen weights: explicit frozen plus non-tradeable existing holdings."""
        fixed = np.where(
            self.frozen_weights > 0,
            self.frozen_weights,
            np.where(~self.tradeable_mask, self.prev_weights, 0.0),
        )
        return fixed.astype(np.float64)

    def liquidity_weight_caps(self) -> np.ndarray:
        n = len(self.symbols)
        caps = np.full(n, float(self.constraints.max_weight), dtype=np.float64)
        if (
            self.constraints.liquidity_participation is not None
            and self.adv20 is not None
            and self.capital > 0
        ):
            adv = np.asarray(self.adv20, dtype=np.float64)
            part = float(self.constraints.liquidity_participation)
            # weight cap so that order value <= participation * ADV20 * rebalance_days? Use
            # single-rebalance order <= participation * ADV20; holding target weight cap
            # roughly participation * ADV20 / capital.
            liq_cap = np.where(adv > 0, part * adv / max(self.capital, 1e-9), 0.0)
            caps = np.minimum(caps, np.maximum(liq_cap, 0.0))
        return caps


@dataclass
class OptimizationResult:
    method: str
    status: str  # optimal | fallback | infeasible | skipped
    symbols: list[str]
    weights: np.ndarray
    diagnostics: dict[str, Any] = field(default_factory=dict)
    infeasibility_reasons: list[str] = field(default_factory=list)
    fallback_used: bool = False
    objective: float | None = None
    constraint_check: dict[str, Any] = field(default_factory=dict)


def check_constraints(
    problem: OptimizationProblem,
    weights: np.ndarray,
    *,
    require_full_investment: bool = False,
) -> dict[str, Any]:
    """Evaluate all constraints on total target weights; lists every violation."""
    c = problem.constraints
    w = np.asarray(weights, dtype=np.float64)
    n = len(w)
    tol = c.tolerance
    violations: list[str] = []
    if len(w) != n:
        return {"satisfied": False, "violations": ["length_mismatch"], "metrics": {}}
    if not np.isfinite(w).all():
        return {"satisfied": False, "violations": ["non_finite_weights"], "metrics": {}}
    frozen = problem.effective_frozen()
    budget = problem.investable_budget
    if c.long_only and (w < -tol).any():
        violations.append("negative_weight")
    locked = frozen > 0
    if locked.any() and (np.abs(w[locked] - frozen[locked]) > tol).any():
        idx = np.flatnonzero(locked & (np.abs(w - frozen) > tol))
        violations.append(f"frozen_position_violation:{len(idx)}")
    caps = problem.liquidity_weight_caps()
    active = frozen <= 0
    if active.any():
        if (w[active] > caps[active] + tol).any():
            over = np.flatnonzero(active & (w > caps + tol))
            violations.append(f"max_weight_or_liquidity_violation:{len(over)}")
        if c.min_weight > 0 and ((w[active] > _EPS_POS) & (w[active] < c.min_weight - tol)).any():
            violations.append("min_weight_violation")
    total = float(w.sum())
    if total > budget + tol:
        violations.append(f"budget_exceeded:{total:.6f}>{budget:.6f}")
    if require_full_investment and abs(total - budget) > max(tol, 1e-4):
        violations.append(f"not_full_invested:{total:.6f}!={budget:.6f}")
    n_pos = int((w > _EPS_POS).sum())
    if c.min_positions and n_pos < c.min_positions:
        violations.append(f"min_positions:{n_pos}<{c.min_positions}")
    if c.max_positions is not None and n_pos > c.max_positions:
        violations.append(f"max_positions:{n_pos}>{c.max_positions}")
    # turnover (one-way) relative to previous weights
    prev = problem.prev_weights if problem.prev_weights is not None else np.zeros(n)
    turnover = 0.5 * float(np.abs(w - prev).sum())
    if c.max_turnover is not None and turnover > c.max_turnover + tol:
        violations.append(f"max_turnover:{turnover:.6f}>{c.max_turnover:.6f}")
    # exposures
    forecast = problem.forecast
    fe = forecast.factor_exposure(w)
    industry = {k.split(":", 1)[1]: v for k, v in fe.items() if k.startswith("industry:")}
    if c.max_industry_weight is not None:
        for ind, val in industry.items():
            if val > c.max_industry_weight + tol:
                violations.append(
                    f"max_industry_weight:{ind}:{val:.4f}>{c.max_industry_weight:.4f}"
                )
    if c.max_industry_deviation is not None and problem.benchmark_weights is not None:
        fe_b = forecast.factor_exposure(np.asarray(problem.benchmark_weights, dtype=np.float64))
        ind_b = {k.split(":", 1)[1]: v for k, v in fe_b.items() if k.startswith("industry:")}
        for ind in sorted(set(industry) | set(ind_b)):
            diff = industry.get(ind, 0.0) - ind_b.get(ind, 0.0)
            if abs(diff) > c.max_industry_deviation + tol:
                violations.append(
                    f"max_industry_deviation:{ind}:{diff:.4f}"
                )
    style = {k: v for k, v in fe.items() if k != "market" and not k.startswith("industry:")}
    for name, limit in c.max_style_exposure.items():
        val = style.get(name, fe.get(f"style:{name}", 0.0))
        if abs(val) > float(limit) + tol:
            violations.append(f"max_style_exposure:{name}:{val:.4f}>{limit}")
    vol = forecast.portfolio_vol(w)
    if c.max_portfolio_vol is not None and vol > c.max_portfolio_vol + tol:
        violations.append(f"max_portfolio_vol:{vol:.4f}>{c.max_portfolio_vol:.4f}")
    te = None
    if c.max_tracking_error is not None and problem.benchmark_weights is not None:
        te = forecast.tracking_error(w, np.asarray(problem.benchmark_weights, dtype=np.float64))
        if te > c.max_tracking_error + tol:
            violations.append(f"max_tracking_error:{te:.4f}>{c.max_tracking_error:.4f}")
    return {
        "satisfied": len(violations) == 0,
        "violations": violations,
        "metrics": {
            "weight_sum": total,
            "cash_weight": float(1.0 - total),
            "n_positions": n_pos,
            "one_way_turnover": turnover,
            "portfolio_vol": vol,
            "tracking_error": te,
            "industry_weights": industry,
            "style_exposures": style,
            "frozen_weight_sum": float(frozen.sum()),
        },
    }


def infeasibility_precheck(problem: OptimizationProblem, *, require_full_investment: bool = True) -> list[str]:
    """Detect obvious infeasible constraint conflicts before calling a solver."""
    c = problem.constraints
    reasons: list[str] = []
    frozen = problem.effective_frozen()
    budget = problem.investable_budget
    frozen_sum = float(frozen.sum())
    remaining = budget - frozen_sum
    if remaining < -c.tolerance:
        reasons.append(
            f"frozen_positions_exceed_investable_budget:{frozen_sum:.4f}>{budget:.4f}"
        )
    active = frozen <= 0
    caps = problem.liquidity_weight_caps()[active]
    n_active = int(active.sum())
    if n_active == 0:
        if remaining > c.tolerance:
            reasons.append("no_active_candidates_but_budget_remaining")
        return reasons
    max_capacity = float(np.maximum(caps, 0.0).sum())
    if max_capacity < remaining - 1e-9:
        reasons.append(
            f"max_weight_capacity_below_budget:{max_capacity:.4f}<{remaining:.4f}"
        )
    if c.min_weight > 0:
        max_names_minw = int(np.floor(remaining / c.min_weight + 1e-9)) if c.min_weight > 0 else n_active
        if max_names_minw < c.min_positions:
            reasons.append(
                f"min_positions_infeasible_with_min_weight:{c.min_positions}*{c.min_weight}>{remaining:.4f}"
            )
        if n_active * c.min_weight > remaining + 1e-9:
            reasons.append(
                f"all_candidates_min_weight_exceeds_budget:{n_active}*{c.min_weight}>{remaining:.4f}"
            )
    if c.max_positions is not None:
        top_caps = np.sort(caps)[::-1][: c.max_positions]
        if float(top_caps.sum()) < remaining - 1e-9:
            reasons.append(
                f"max_positions_capacity_below_budget:{c.max_positions}_positions_cap={float(top_caps.sum()):.4f}<{remaining:.4f}"
            )
        if c.min_positions > c.max_positions:
            reasons.append("min_positions_exceeds_max_positions")
    if c.max_industry_weight is not None:
        # check whether industry caps leave enough capacity using exposure matrix
        ind_cols = [
            j for j, name in enumerate(problem.forecast.factor_names) if name.startswith("industry:")
        ]
        if ind_cols:
            X = problem.forecast.exposures[:, ind_cols]
            # each stock contributes to at most one industry dummy; maximal capacity
            # bounded by sum over industries of max_ind_weight plus unknown-industry stocks
            known_any = X.sum(axis=1) > 0
            cap_known = float(X @ (np.full(len(ind_cols), c.max_industry_weight)))
            unk_cap = float(caps[~known_any].sum()) if (~known_any).any() else 0.0
            if cap_known + unk_cap < remaining - 1e-9:
                reasons.append(
                    f"max_industry_weight_capacity_below_budget:{cap_known + unk_cap:.4f}<{remaining:.4f}"
                )
    return reasons


def resolve_fallback(
    method: str,
    problem: OptimizationProblem,
    reasons: list[str],
    *,
    objective: float | None = None,
) -> OptimizationResult:
    """Explicit fallback when constraints are infeasible (never silent)."""
    c = problem.constraints
    frozen = problem.effective_frozen()
    if not c.allow_fallback:
        chk = check_constraints(problem, frozen)
        return OptimizationResult(
            method=method,
            status="infeasible",
            symbols=list(problem.symbols),
            weights=frozen.copy(),
            diagnostics={"constraint_check": chk},
            infeasibility_reasons=reasons,
            fallback_used=False,
            objective=objective,
            constraint_check=chk,
        )
    budget = problem.investable_budget
    remaining = max(0.0, budget - float(frozen.sum()))
    if c.fallback_method == "previous_weights" and problem.prev_weights is not None:
        w = np.asarray(problem.prev_weights, dtype=np.float64).copy()
        w[frozen > 0] = frozen[frozen > 0]
        # keep budget if previous exceeds
        if w.sum() > budget + 1e-9 and w.sum() > 0:
            w = w * (budget / w.sum())
            w[frozen > 0] = frozen[frozen > 0]
        fb_name = "previous_weights"
    elif c.fallback_method == "cash":
        w = frozen.copy()
        fb_name = "cash"
    else:
        # equal weight over tradeable active candidates (or all active)
        active = np.flatnonzero(frozen <= 0)
        if c.max_positions is not None:
            allowed_active = max(0, int(c.max_positions) - int((frozen > 0).sum()))
            if len(active) > allowed_active:
                order = np.argsort(-np.nan_to_num(problem.alpha[active], nan=-1e18), kind="mergesort")
                active = active[order[:allowed_active]]
        w = frozen.copy()
        if len(active) and remaining > 0:
            caps = problem.liquidity_weight_caps()[active]
            ww = np.full(len(active), remaining / len(active), dtype=np.float64)
            # water-fill under caps (leave excess cash)
            for _ in range(8):
                over = ww > caps + 1e-12
                if not over.any():
                    break
                excess = float((ww[over] - caps[over]).sum())
                ww[over] = caps[over]
                free = ~over
                if not free.any():
                    break
                ww[free] += excess / int(free.sum())
            w[active] = ww
        fb_name = "equal_weight"
    chk = check_constraints(problem, w)
    return OptimizationResult(
        method=method,
        status="fallback",
        symbols=list(problem.symbols),
        weights=w,
        diagnostics={
            "fallback_method": fb_name,
            "original_infeasibility_reasons": reasons,
            "constraint_check": chk,
        },
        infeasibility_reasons=reasons,
        fallback_used=True,
        objective=objective,
        constraint_check=chk,
    )


class PortfolioOptimizer(ABC):
    name = "base"

    @abstractmethod
    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        raise NotImplementedError

    def _finalize(
        self,
        problem: OptimizationProblem,
        weights: np.ndarray,
        *,
        objective: float | None = None,
        diagnostics: dict[str, Any] | None = None,
        require_full_investment: bool = False,
    ) -> OptimizationResult:
        chk = check_constraints(problem, weights, require_full_investment=require_full_investment)
        status = "optimal" if chk["satisfied"] else "infeasible"
        reasons = list(chk["violations"])
        if reasons:
            fb = resolve_fallback(self.name, problem, reasons, objective=objective)
            if diagnostics:
                fb.diagnostics.update(diagnostics)
            return fb
        return OptimizationResult(
            method=self.name,
            status=status,
            symbols=list(problem.symbols),
            weights=np.asarray(weights, dtype=np.float64),
            diagnostics=diagnostics or {},
            infeasibility_reasons=[],
            fallback_used=False,
            objective=objective,
            constraint_check=chk,
        )
