"""Phase 7 models: accounts, positions, orders, trades, ledger, lifecycle enums."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from quantlab.paper.util import D, dec_str


class AccountKind(StrEnum):
    PAPER = "PAPER"
    BENCHMARK_THEORETICAL = "BENCHMARK_THEORETICAL"


class AccountStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PENDING_START = "PENDING_START"
    RECONCILIATION_BLOCKED = "RECONCILIATION_BLOCKED"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


class OrderStatus(StrEnum):
    CREATED = "CREATED"
    VALIDATED = "VALIDATED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    DEFERRED = "DEFERRED"


class RejectionReason(StrEnum):
    INSUFFICIENT_CASH = "insufficient_cash"
    INSUFFICIENT_POSITION = "insufficient_position"
    T_PLUS_ONE = "t_plus_one"
    SUSPENDED = "suspended"
    LIMIT_UP = "limit_up"
    LIMIT_DOWN = "limit_down"
    MISSING_BAR = "missing_bar"
    DELISTED = "delisted"
    INVALID_PRICE = "invalid_price"
    LOT_SIZE = "lot_size"
    LIQUIDITY = "liquidity"
    STALE_PRICE = "stale_price"
    DATA_MISSING = "data_missing"
    RECONCILIATION_BLOCKED = "reconciliation_blocked"
    RISK_FROZEN = "risk_frozen"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


class BrokerModel(StrEnum):
    THEORETICAL_OPEN = "THEORETICAL_OPEN"
    CONSERVATIVE_OPEN = "CONSERVATIVE_OPEN"
    ADV_CONSTRAINED = "ADV_CONSTRAINED"
    STRESS_EXECUTION = "STRESS_EXECUTION"


class Provenance(StrEnum):
    TRUE_PROSPECTIVE = "TRUE_PROSPECTIVE"
    BACKFILLED = "BACKFILLED"
    INVALID = "INVALID"
    INCONCLUSIVE = "INCONCLUSIVE"


class EvalLifecycle(StrEnum):
    PENDING = "PENDING"
    WAITING_FOR_ENTRY = "WAITING_FOR_ENTRY"
    WAITING_FOR_EXIT = "WAITING_FOR_EXIT"
    WAITING_FOR_DATA = "WAITING_FOR_DATA"
    PARTIALLY_EVALUATED = "PARTIALLY_EVALUATED"
    EVALUATED = "EVALUATED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


LEGACY_LIFECYCLE = ("INSUFFICIENT_DATA", "MISSED")
EVAL_TERMINAL = {"EVALUATED", "FAILED", "BLOCKED"}


class LedgerEventType(StrEnum):
    INITIAL_CAPITAL = "INITIAL_CAPITAL"
    BUY = "BUY"
    SELL = "SELL"
    COMMISSION = "COMMISSION"
    STAMP_DUTY = "STAMP_DUTY"
    TRANSFER_FEE = "TRANSFER_FEE"
    SLIPPAGE = "SLIPPAGE"
    DIVIDEND = "DIVIDEND"
    BONUS_SHARE = "BONUS_SHARE"
    DELISTING_SETTLEMENT = "DELISTING_SETTLEMENT"
    CASH_FREEZE = "CASH_FREEZE"
    CASH_RELEASE = "CASH_RELEASE"
    MARK_TO_MARKET = "MARK_TO_MARKET"
    CORRECTION = "CORRECTION"


@dataclass
class Position:
    symbol: str
    account_id: str
    total_quantity: int = 0
    available_quantity: int = 0
    frozen_quantity: int = 0
    today_buy_quantity: int = 0
    average_cost: float = 0.0
    last_price: float = 0.0
    market_value: float = 0.0
    target_weight: float = 0.0
    actual_weight: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    holding_days: int = 0
    entry_date: str | None = None
    last_trade_date: str | None = None
    valuation_status: str = "LIVE_PRICE"
    suspension_status: str = "TRADING"
    delisting_status: str = "LISTED"
    stale_days: int = 0
    price_as_of: str | None = None
    last_valid_price: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Order:
    order_id: str
    account_id: str
    prediction_id: str | None
    symbol: str
    side: str  # BUY | SELL
    requested_quantity: int
    filled_quantity: int = 0
    remaining_quantity: int = 0
    reference_price: float | None = None
    average_fill_price: float | None = None
    order_type: str = "MARKET_OPEN"
    submitted_at: str | None = None
    target_execution_time: str | None = None
    status: str = str(OrderStatus.CREATED)
    reject_reason: str | None = None
    cost: float = 0.0
    source_signal: str | None = None
    idempotency_key: str | None = None
    trading_date: str | None = None
    broker_model: str | None = None
    target_weight: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Trade:
    trade_id: str
    order_id: str
    account_id: str
    symbol: str
    side: str
    quantity: int
    price: float
    notional: float
    commission: float
    stamp_duty: float
    transfer_fee: float
    slippage_cost: float
    impact_cost: float
    total_cost: float
    trading_date: str
    executed_at: str
    broker_model: str
    idempotency_key: str | None = None
    # Phase 8.3.1 versioned execution fields (optional for legacy positional construction)
    reference_price: float | None = None
    execution_price: float | None = None
    execution_notional: float | None = None
    effective_price: float | None = None
    total_execution_cost: float | None = None
    execution_model_version: str = "THEORETICAL_OPEN_V1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExecutionReport:
    order_id: str
    trade_id: str | None
    status: str
    filled_quantity: int
    remaining_quantity: int
    average_fill_price: float | None
    fees: dict[str, float]
    reject_reason: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def money_str(value: Any) -> str:
    return dec_str(D(value))
