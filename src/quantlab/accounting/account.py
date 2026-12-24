"""Accounting primitives: positions, corporate actions, cost basis, P&L, identity.

Cost-basis convention (weighted average, documented in reports):

* Buy: ``cost_basis += notional + commission + transfer_fee`` (buy fees are
  capitalised). Sell-side stamp duty is a sell cost, not capitalised.
* Sell: ``sold_basis = cost_basis * qty / shares_before``;
  ``realized_pnl = proceeds - sold_basis`` where ``proceeds = notional -
  commission - stamp_duty - transfer_fee``; remaining basis is reduced
  proportionally.
* Bonus/transfer shares keep total cost basis unchanged (per-share average cost
  falls). Cash dividends do not reduce cost basis.
* Unrealized P&L = ``shares * mark_price - cost_basis``.
* Account identity checked daily:
  ``total_assets = cash + sum(shares * mark) + dividends_receivable`` (no
  liabilities, no leverage). NAV = total_assets in CNY (no unitisation).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CorporateActionEvent:
    symbol: str
    ex_date: dt.date
    cash_dividend_per_share: float = 0.0
    bonus_shares_per_share: float = 0.0
    transfer_shares_per_share: float = 0.0
    record_date: dt.date | None = None
    pay_date: dt.date | None = None
    source: str | None = None

    @property
    def share_ratio_add(self) -> float:
        return self.bonus_shares_per_share + self.transfer_shares_per_share


@dataclass
class Position:
    symbol: str
    shares: int = 0
    sellable: int = 0
    cost_basis: float = 0.0
    close: float = 0.0
    target_weight: float = 0.0

    @property
    def market_value(self) -> float:
        return self.shares * self.close

    @property
    def avg_cost(self) -> float:
        return self.cost_basis / self.shares if self.shares > 0 else 0.0

    @property
    def unrealized_pnl(self) -> float:
        return self.market_value - self.cost_basis if self.shares > 0 else 0.0


@dataclass
class Account:
    """Reference account used by tests / independent cross-checks.

    The vectorised engine applies the same :func:`apply_corporate_action`,
    :func:`cost_basis_after_buy` and :func:`realized_pnl_on_sell` functions on
    numpy arrays; this class is a straightforward per-symbol reference.
    """

    cash: float
    dividends_receivable: float = 0.0
    positions: dict[str, Position] = field(default_factory=dict)
    realized_pnl: float = 0.0

    def position(self, symbol: str) -> Position:
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]

    def total_assets(self) -> float:
        return (
            self.cash
            + self.dividends_receivable
            + sum(p.market_value for p in self.positions.values())
        )

    def position_value(self) -> float:
        return sum(p.market_value for p in self.positions.values())

    def unrealized_pnl(self) -> float:
        return sum(p.unrealized_pnl for p in self.positions.values())


def bonus_shares_after(
    shares_before: int | float, bonus: float, transfer: float, *, integer: bool = True
) -> int | float:
    ratio = 1.0 + bonus + transfer
    if integer:
        return int(math.floor(shares_before * ratio + 1e-9))
    return float(shares_before * ratio)


def dividend_amounts(
    shares_before: int | float, cash_dividend_per_share: float, tax_rate: float
) -> tuple[float, float, float]:
    """Return (gross, tax, net) cash dividend for pre-ex-date holdings."""
    if shares_before <= 0 or cash_dividend_per_share <= 0:
        return 0.0, 0.0, 0.0
    gross = float(shares_before) * float(cash_dividend_per_share)
    tax = gross * float(tax_rate)
    return gross, tax, gross - tax


def cost_basis_after_buy(
    cost_basis_before: float, notional: float, commission: float, transfer_fee: float
) -> float:
    return float(cost_basis_before) + float(notional) + float(commission) + float(transfer_fee)


def realized_pnl_on_sell(
    cost_basis_before: float,
    shares_before: int | float,
    sold_shares: int | float,
    proceeds: float,
) -> tuple[float, float, float]:
    """Return (remaining_cost_basis, sold_cost_basis, realized_pnl)."""
    if shares_before <= 0 or sold_shares <= 0:
        return float(cost_basis_before), 0.0, 0.0
    sold_basis = float(cost_basis_before) * float(sold_shares) / float(shares_before)
    remaining = max(0.0, float(cost_basis_before) - sold_basis)
    if sold_shares >= shares_before - 1e-9:
        # full exit: avoid floating dust
        sold_basis = float(cost_basis_before)
        remaining = 0.0
    return remaining, sold_basis, float(proceeds) - sold_basis


def effective_delisted_haircut(policy: str, haircut: float) -> float:
    if policy == "zero_write_off":
        return 1.0
    if policy == "haircut":
        return max(0.0, min(1.0, float(haircut)))
    return 0.0


def valuation_mark(last_close: float, *, delisted_frozen: bool, haircut: float) -> float:
    if last_close != last_close or last_close <= 0:
        return 0.0
    if delisted_frozen and haircut > 0:
        return float(last_close) * (1.0 - haircut)
    return float(last_close)


def check_account_identity(
    *,
    cash: float,
    position_value: float,
    dividends_receivable: float,
    total_assets: float,
    tolerance: float = 1e-6,
) -> None:
    expected = cash + position_value + dividends_receivable
    if abs(expected - total_assets) > max(tolerance, 1e-8 * abs(expected)):
        raise ValueError(
            f"account identity violated: cash {cash} + positions {position_value} + "
            f"receivable {dividends_receivable} = {expected} != total assets {total_assets}"
        )
    if cash < -tolerance:
        raise ValueError(f"cash is negative: {cash}")


def account_snapshot(account: Account, date: dt.date) -> dict[str, Any]:
    return {
        "date": date,
        "cash": account.cash,
        "dividends_receivable": account.dividends_receivable,
        "position_value": account.position_value(),
        "total_assets": account.total_assets(),
        "realized_pnl": account.realized_pnl,
        "unrealized_pnl": account.unrealized_pnl(),
    }
