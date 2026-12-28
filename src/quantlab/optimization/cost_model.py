"""Transaction cost model shared by cost-aware optimization & attribution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class TransactionCostModel:
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    stamp_duty_rate: float = 0.0005  # sell side (historical average; engine uses date schedule)
    transfer_fee_rate: float = 0.00001
    slippage_bps: float = 5.0
    impact_coefficient: float = 0.0  # optional sqrt-impact coefficient Y
    impact_sigma: float = 0.02
    capital: float = 1_000_000.0

    def estimate(
        self,
        weights: np.ndarray,
        prev_weights: np.ndarray,
        *,
        adv20: np.ndarray | None = None,
        capital: float | None = None,
    ) -> dict[str, Any]:
        w = np.asarray(weights, dtype=np.float64)
        wp = np.asarray(prev_weights, dtype=np.float64)
        cap = float(capital if capital is not None else self.capital)
        dw = w - wp
        buy_notional = np.maximum(dw, 0.0) * cap
        sell_notional = np.maximum(-dw, 0.0) * cap
        commission = np.where(
            (buy_notional + sell_notional) > 0,
            np.maximum(
                self.commission_rate * (buy_notional + sell_notional),
                self.min_commission,
            ),
            0.0,
        )
        stamp = self.stamp_duty_rate * sell_notional
        transfer = self.transfer_fee_rate * (buy_notional + sell_notional)
        slip_rate = self.slippage_bps / 10000.0
        slippage = slip_rate * (buy_notional + sell_notional)
        impact = np.zeros_like(slippage)
        if self.impact_coefficient > 0 and adv20 is not None:
            adv = np.asarray(adv20, dtype=np.float64)
            ok = (adv > 0) & ((buy_notional + sell_notional) > 0)
            order_val = buy_notional + sell_notional
            participation = np.where(ok, order_val / np.maximum(adv, 1.0), 0.0)
            impact_rate = self.impact_coefficient * self.impact_sigma * np.sqrt(
                np.maximum(participation, 0.0)
            ) / 100.0
            impact = np.where(ok, impact_rate * order_val, 0.0)
        total = commission + stamp + transfer + slippage + impact
        return {
            "total_cost": float(total.sum()),
            "total_cost_weight": float(total.sum() / cap) if cap > 0 else None,
            "commission": float(commission.sum()),
            "stamp_duty": float(stamp.sum()),
            "transfer_fee": float(transfer.sum()),
            "slippage": float(slippage.sum()),
            "impact": float(impact.sum()),
            "buy_notional": float(buy_notional.sum()),
            "sell_notional": float(sell_notional.sum()),
            "one_way_turnover": float(0.5 * np.abs(dw).sum()),
            "two_way_turnover": float(np.abs(dw).sum()),
        }
