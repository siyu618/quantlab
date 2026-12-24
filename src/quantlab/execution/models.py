"""Order / trade models, order states and rejection reasons."""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any


class OrderStatus(StrEnum):
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class RejectionReason(StrEnum):
    INSUFFICIENT_CASH = "insufficient_cash"
    INSUFFICIENT_CASH_REDUCED = "insufficient_cash_reduced"
    INSUFFICIENT_POSITION = "insufficient_position"
    T_PLUS_ONE = "t_plus_one"
    SUSPENDED = "suspended_zero_volume"
    LIMIT_UP = "limit_up"
    LIMIT_DOWN = "limit_down"
    MISSING_BAR = "missing_bar"
    INVALID_PRICE = "invalid_price"
    DELISTED = "delisted_no_bar"
    LOT_SIZE = "lot_size"
    LIQUIDITY = "liquidity"
    LIMIT_STATUS_UNKNOWN = "limit_status_unknown"


@dataclass
class Order:
    order_id: str
    date: dt.date
    signal_date: dt.date | None
    symbol: str
    side: str  # BUY | SELL
    requested_shares: int
    filled_shares: int = 0
    status: str = OrderStatus.CREATED
    reason: str | None = None
    target_weight: float | None = None
    signal_value: float | None = None
    rank: int | None = None
    factor: str | None = None
    open_price: float | None = None
    exec_price: float | None = None
    notional: float = 0.0
    commission: float = 0.0
    stamp_duty: float = 0.0
    transfer_fee: float = 0.0
    slippage_cost: float = 0.0
    cash_after: float | None = None
    shares_after: int | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = str(self.status)
        d["reason"] = str(self.reason) if self.reason is not None else None
        return d
