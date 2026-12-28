"""Turnover analytics and transaction-cost-aware optimizer."""

from __future__ import annotations

import numpy as np

from quantlab.optimization.base import OptimizationProblem, OptimizationResult, PortfolioOptimizer
from quantlab.optimization.cost_model import TransactionCostModel
from quantlab.optimization.mean_variance import _sigma_w, standardize_alpha
from quantlab.optimization.solver import solve_portfolio


def one_way_turnover(weights: np.ndarray, prev_weights: np.ndarray) -> float:
    w = np.asarray(weights, dtype=np.float64)
    wp = np.asarray(prev_weights, dtype=np.float64)
    return float(0.5 * np.abs(w - wp).sum())


class TransactionCostAwareOptimizer(PortfolioOptimizer):
    name = "transaction_cost_aware"

    def __init__(self, max_candidates: int | None = None) -> None:
        self.max_candidates = max_candidates

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        fc = problem.forecast
        n = len(problem.symbols)
        a_std, a_diag = standardize_alpha(problem.alpha)
        lam = float(problem.risk_aversion)
        gamma_turn = float(problem.turnover_aversion)
        cost_model: TransactionCostModel = problem.cost_model or TransactionCostModel(
            capital=problem.capital
        )
        capital = max(float(problem.capital), 1.0)
        prev = np.asarray(problem.prev_weights, dtype=np.float64)
        eps = 1e-8
        comm_rate = float(cost_model.commission_rate)
        min_comm = float(cost_model.min_commission)
        stamp_rate = float(cost_model.stamp_duty_rate)
        transfer_rate = float(cost_model.transfer_fee_rate)
        slip_rate = float(cost_model.slippage_bps) / 10000.0
        impact_y = float(cost_model.impact_coefficient)
        impact_sigma = float(cost_model.impact_sigma)
        adv = (
            np.asarray(problem.adv20, dtype=np.float64)
            if problem.adv20 is not None
            else None
        )

        def cost_weight_and_grad(w: np.ndarray) -> tuple[float, np.ndarray]:
            d = w - prev
            order_val = np.abs(d) * capital
            two_way = order_val
            # commission with minimum per traded stock
            comm = np.where(two_way > 0, np.maximum(comm_rate * two_way, min_comm), 0.0)
            # analytic subgradient (0 where min commission floor binds)
            comm_grad = np.where(
                (two_way > 0) & (comm_rate * two_way >= min_comm),
                comm_rate * capital * np.sign(d),
                0.0,
            )
            sell = np.maximum(-d, 0.0) * capital
            stamp = stamp_rate * sell
            stamp_grad = np.where(d < 0, -stamp_rate * capital, 0.0)
            transfer = transfer_rate * two_way
            transfer_grad = transfer_rate * capital * np.sign(d)
            slip = slip_rate * two_way
            slip_grad = slip_rate * capital * np.sign(d)
            impact = np.zeros_like(d)
            impact_grad = np.zeros_like(d)
            if impact_y > 0 and adv is not None:
                ok = (adv > 0) & (np.abs(d) > 0)
                # impact cost = (Y*sigma/100) * order_val * sqrt(order_val/adv)
                coef = impact_y * impact_sigma / 100.0
                ratio = np.where(ok, order_val / np.maximum(adv, 1.0), 0.0)
                impact = np.where(ok, coef * order_val * np.sqrt(np.maximum(ratio, 0.0)), 0.0)
                impact_grad = np.where(
                    ok,
                    coef * 1.5 * capital * np.sqrt(np.maximum(np.abs(d) * capital / np.maximum(adv, 1.0), 0.0))
                    * np.sign(d),
                    0.0,
                )
            total = comm + stamp + transfer + slip + impact
            grad = (comm_grad + stamp_grad + transfer_grad + slip_grad + impact_grad) / capital
            return float(total.sum() / capital), grad

        def smooth_abs(d: np.ndarray) -> np.ndarray:
            return np.sqrt(d * d + eps * eps)

        def obj(w: np.ndarray) -> float:
            d = w - prev
            tc, _ = cost_weight_and_grad(w)
            return float(
                -(
                    a_std @ w
                    - lam * fc.portfolio_variance(w)
                    - gamma_turn * 0.5 * float(smooth_abs(d).sum())
                    - tc
                )
            )

        def grad(w: np.ndarray) -> np.ndarray:
            d = w - prev
            sigma_w = _sigma_w(problem, w)
            _, tc_grad = cost_weight_and_grad(w)
            turn_grad = 0.5 * d / smooth_abs(d)
            return -(
                a_std
                - 2.0 * lam * sigma_w
                - gamma_turn * turn_grad
                - tc_grad
            )

        return solve_portfolio(
            self.name,
            problem,
            obj,
            grad,
            require_full_investment=True,
            max_candidates=self.max_candidates,
            diagnostics={
                "objective": "maximize alpha_std'w - lambda_risk*w'Sigma w - lambda_turnover*0.5||w-w_prev||_1 - estimated_cost(w,w_prev)",
                "alpha_standardization": a_diag,
                "risk_aversion": lam,
                "turnover_aversion": gamma_turn,
                "cost_model": {
                    "commission_rate": comm_rate,
                    "min_commission": min_comm,
                    "stamp_duty_rate": stamp_rate,
                    "transfer_fee_rate": transfer_rate,
                    "slippage_bps": cost_model.slippage_bps,
                    "impact_coefficient": impact_y,
                },
                "capital": capital,
                "cost_function": cost_weight_and_grad(problem.prev_weights.copy() if prev is not None else np.zeros(n))[0],
                "prev_turnover_one_way": one_way_turnover(problem.prev_weights, prev),
            },
        )
