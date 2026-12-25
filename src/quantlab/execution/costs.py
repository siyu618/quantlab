"""Transaction-cost model with historical statutory schedules and cost multiplier.

Assumptions (stated in every backtest report; configurable/overridable):

* **Commission**: ``round(max(min_commission, notional * commission_rate), 2)``
  per order (minimum applies per fill). Default 3 bps, min CNY 5.
* **Stamp duty (sell side)**: historical schedule from public statutory rates:
  sell-side 0.10% for trade dates 2008-09-19 .. 2023-08-27 and 0.05% from
  2023-08-28; before 2008-09-19 a simplified bilateral 0.10% rate is used
  (outside the default 2016+ backtest window). Configurable to ``fixed`` rate or
  ``off``.
* **Transfer fee (过户费)**: historical statutory schedule: 0.006% both sides
  before 2015-08-01, 0.002% 2015-08-01 .. 2022-04-28, 0.001% from 2022-04-29
  (both exchanges simplified to the same schedule; computed on notional).
  Configurable to ``fixed`` or ``off``.
* **Slippage**: proportional ``slippage_bps`` (adverse: buy above open, sell
  below open), fixed CNY per share (``slippage_mode=fixed``), or off.
* **cost_multiplier**: multiplies commission (rate and minimum), stamp duty,
  transfer fee and slippage; used for the 0x / 1x / 2x cost-sensitivity
  experiments with identical strategy parameters and data version.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from quantlab.execution.rules import LotRule

# Effective date -> (sell_rate, both_sides_rate)
_STAMP_SCHEDULE: tuple[tuple[dt.date, float, float], ...] = (
    (dt.date(2023, 8, 28), 0.0005, 0.0),
    (dt.date(2008, 9, 19), 0.0010, 0.0),
    (dt.date(2007, 5, 30), 0.0010, 0.0010),
    (dt.date(1990, 1, 1), 0.0010, 0.0010),
)

# Effective date -> bilateral transfer fee rate
_TRANSFER_SCHEDULE: tuple[tuple[dt.date, float], ...] = (
    (dt.date(2022, 4, 29), 0.00001),
    (dt.date(2015, 8, 1), 0.00002),
    (dt.date(1990, 1, 1), 0.00006),
)


def historical_stamp_duty_rates(date: dt.date) -> tuple[float, float]:
    """Return (sell_rate, both_sides_rate) effective on ``date``."""
    for eff, sell, both in _STAMP_SCHEDULE:
        if date >= eff:
            return sell, both
    return 0.001, 0.001


def historical_transfer_fee_rate(date: dt.date) -> float:
    for eff, rate in _TRANSFER_SCHEDULE:
        if date >= eff:
            return rate
    return 0.00006


@dataclass(frozen=True)
class CostModel:
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    stamp_duty_mode: str = "historical"  # historical | fixed | off
    stamp_duty_rate: float = 0.0005
    transfer_fee_mode: str = "historical"  # historical | fixed | off
    transfer_fee_rate: float = 0.0
    slippage_mode: str = "bps"  # bps | fixed | off
    slippage_bps: float = 2.0
    slippage_fixed: float = 0.0
    cost_multiplier: float = 1.0

    def execution_price(self, open_price: float, side: str, impact_frac: float = 0.0) -> float:
        mult = self.cost_multiplier
        if open_price <= 0:
            return float(open_price)
        if self.slippage_mode == "off" or mult == 0:
            price = float(open_price)
        elif self.slippage_mode == "fixed":
            adj = float(self.slippage_fixed) * mult
            # keep price strictly positive on sells
            price = open_price + adj if side == "BUY" else max(1e-6, open_price - adj)
        else:
            slip = (self.slippage_bps / 10_000.0) * mult
            price = open_price * (1.0 + slip) if side == "BUY" else open_price * (1.0 - slip)
        if impact_frac and impact_frac > 0:
            # Explicit adverse market-impact stress adjustment (not scaled by cost_multiplier).
            price = price * (1.0 + impact_frac) if side == "BUY" else price * (1.0 - impact_frac)
        return max(1e-6, price)

    def commission(self, notional: float) -> float:
        if notional <= 0 or self.cost_multiplier == 0:
            return 0.0
        mult = self.cost_multiplier
        rate = self.commission_rate * mult
        minimum = self.min_commission * mult
        return round(max(minimum, notional * rate), 2)

    def stamp_duty_rate_for(self, date: dt.date) -> float:
        if self.stamp_duty_mode == "off" or self.cost_multiplier == 0:
            return 0.0
        if self.stamp_duty_mode == "fixed":
            base = self.stamp_duty_rate
        else:
            base = historical_stamp_duty_rates(date)[0]
        return base * self.cost_multiplier

    def stamp_duty(self, date: dt.date, side: str, notional: float) -> float:
        if side != "SELL" or notional <= 0:
            return 0.0
        if self.stamp_duty_mode == "off" or self.cost_multiplier == 0:
            return 0.0
        if self.stamp_duty_mode == "fixed":
            rate = self.stamp_duty_rate * self.cost_multiplier
        else:
            sell_rate, both_rate = historical_stamp_duty_rates(date)
            rate = (sell_rate + both_rate) * self.cost_multiplier
        return round(notional * rate, 2)

    def transfer_fee_rate_for(self, date: dt.date) -> float:
        if self.transfer_fee_mode == "off" or self.cost_multiplier == 0:
            return 0.0
        if self.transfer_fee_mode == "fixed":
            base = self.transfer_fee_rate
        else:
            base = historical_transfer_fee_rate(date)
        return base * self.cost_multiplier

    def transfer_fee(self, date: dt.date, notional: float) -> float:
        if notional <= 0:
            return 0.0
        rate = self.transfer_fee_rate_for(date)
        if rate <= 0:
            return 0.0
        return round(notional * rate, 2)

    @staticmethod
    def slippage_cost(shares: int, open_price: float, exec_price: float) -> float:
        return float(shares * abs(exec_price - open_price))

    def describe(self) -> dict[str, Any]:
        return {
            "commission_rate": self.commission_rate * self.cost_multiplier,
            "min_commission": self.min_commission * self.cost_multiplier,
            "stamp_duty_mode": self.stamp_duty_mode,
            "stamp_duty_fixed_rate": self.stamp_duty_rate * self.cost_multiplier
            if self.stamp_duty_mode == "fixed"
            else None,
            "stamp_duty_historical_schedule": (
                "sell-side 0.10% 2008-09-19..2023-08-27; sell-side 0.05% from 2023-08-28; "
                "pre-2008-09-19 simplified bilateral 0.10% (outside default 2016+ window)"
            ),
            "transfer_fee_mode": self.transfer_fee_mode,
            "transfer_fee_fixed_rate": self.transfer_fee_rate * self.cost_multiplier
            if self.transfer_fee_mode == "fixed"
            else None,
            "transfer_fee_historical_schedule": (
                "both sides: 0.006% before 2015-08-01; 0.002% 2015-08-01..2022-04-28; "
                "0.001% from 2022-04-29 (both exchanges simplified)"
            ),
            "slippage_mode": self.slippage_mode,
            "slippage_bps_effective": self.slippage_bps * self.cost_multiplier
            if self.slippage_mode == "bps"
            else None,
            "slippage_fixed_effective": self.slippage_fixed * self.cost_multiplier
            if self.slippage_mode == "fixed"
            else None,
            "cost_multiplier": self.cost_multiplier,
            "rounding": "commission, stamp duty and transfer fee rounded to CNY cents",
        }


@dataclass
class Broker:
    """Execution helper used by the portfolio engine: prices, fees, lot sizing."""

    cost_model: CostModel = field(default_factory=CostModel)
    lot_size: int = 100
    t_plus_one: bool = True
    slippage_bps: float = 0.0  # kept for backwards-compatible introspection

    def execution_price(self, open_price: float, side: str, impact_frac: float = 0.0) -> float:
        return self.cost_model.execution_price(open_price, side, impact_frac)

    def fees(
        self,
        *,
        date: dt.date,
        side: str,
        open_price: float,
        shares: int,
        impact_frac: float = 0.0,
    ) -> dict[str, float]:
        base_price = self.cost_model.execution_price(open_price, side)
        exec_price = self.cost_model.execution_price(open_price, side, impact_frac)
        notional = shares * exec_price
        commission = self.cost_model.commission(notional)
        stamp = self.cost_model.stamp_duty(date, side, notional)
        transfer = self.cost_model.transfer_fee(date, notional)
        slip = self.cost_model.slippage_cost(shares, open_price, exec_price)
        impact_cost = float(shares * abs(exec_price - base_price))
        return {
            "exec_price": exec_price,
            "notional": notional,
            "commission": commission,
            "stamp_duty": stamp,
            "transfer_fee": transfer,
            "slippage_cost": slip,
            "impact_cost": impact_cost,
        }

    def max_affordable_lots(self, cash: float, exec_price: float) -> int:
        if cash <= 0 or exec_price <= 0 or self.lot_size < 1:
            return 0
        lots = int(cash // (exec_price * self.lot_size))
        while lots > 0:
            shares = lots * self.lot_size
            notional = shares * exec_price
            # commission min is amount-independent; transfer fee is proportional
            if notional + self.cost_model.commission(notional) <= cash + 1e-9:
                # transfer fee is tiny but included by caller's exact check
                break
            lots -= 1
        return lots

    def max_affordable_shares(
        self,
        *,
        cash: float,
        exec_price: float,
        rule: LotRule,
        date: dt.date,
    ) -> int:  # exec_price already includes slippage/impact
        """Largest board-lot-aligned buy quantity whose all-in cost fits ``cash``.

        Binary search over aligned quantities; exact commission (including the
        minimum) and historical transfer fee are evaluated at each step.
        """
        if cash <= 0 or exec_price <= 0 or rule.min_qty < 1 or rule.step < 1:
            return 0
        max_qty = rule.align_buy(int(cash // exec_price))
        if max_qty <= 0:
            return 0
        max_k = (max_qty - rule.min_qty) // rule.step
        lo, hi, best = 0, max_k, -1
        while lo <= hi:
            mid = (lo + hi) // 2
            qty = rule.min_qty + mid * rule.step
            notional = qty * exec_price
            cost = (
                notional
                + self.cost_model.commission(notional)
                + self.cost_model.transfer_fee(date, notional)
            )
            if cost <= cash + 1e-9:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return 0 if best < 0 else rule.min_qty + best * rule.step
