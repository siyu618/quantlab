"""Fully local paper broker simulator reusing the backtest cost/lot/limit rules.

Models (all purely local, no broker, no real orders):

* ``THEORETICAL_OPEN``: unlimited size at the real public opening price with
  configured slippage and statutory fees.
* ``CONSERVATIVE_OPEN``: opening-auction liquidity is NOT public data; fill
  capacity is capped at a documented assumption (``conservative_open_fraction``
  of the previous trading day's volume, known before the open).
* ``ADV_CONSTRAINED``: fills capped at ``participation_rate`` of the prior 20
  trading-day average volume (strictly before the execution date).
* ``STRESS_EXECUTION``: higher slippage (``stress_slippage_mult``), extra adverse
  impact and a reduced ADV participation cap.

The target-day open is the only target-day price used; same-day high/low/close
and full-day target-day volume are never consulted for execution decisions.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from quantlab.execution.costs import CostModel
from quantlab.execution.rules import (
    board_of,
    ex_rights_reference_price,
    lot_rule_for,
    theoretical_limit_reason,
)
from quantlab.paper.data import MarketData
from quantlab.paper.models import BrokerModel, ExecutionReport, RejectionReason, Trade
from quantlab.paper.util import D, fnum, money
from quantlab.paper.util import price as quantize_price

DEFAULT_ASSUMPTIONS = {
    "price_source": "real public opening price (warehouse stock_bars open)",
    "fee_source": "historical statutory schedules in execution/costs.py",
    "sizing": "simulation assumption; not real auction volume or order-book queue",
    "unavailable": "opening-auction volume, order-book depth, exact fills, market impact calibration",
}


@dataclass
class BrokerConfig:
    model: str = str(BrokerModel.THEORETICAL_OPEN)
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    slippage_bps: float = 5.0
    stamp_duty_mode: str = "historical"
    transfer_fee_mode: str = "historical"
    lot_size: int = 100
    board_lot_rules: bool = True
    participation_rate: float = 0.10
    conservative_open_fraction: float = 0.05
    stress_slippage_mult: float = 3.0
    stress_impact_frac: float = 0.002
    delisted_haircut: float = 0.0
    dividend_tax_rate: float = 0.0
    execution_model_version: str = "THEORETICAL_OPEN_V2"

    def cost_model(self) -> CostModel:
        slip = self.slippage_bps * (self.stress_slippage_mult if self.model == str(BrokerModel.STRESS_EXECUTION) else 1.0)
        return CostModel(
            commission_rate=self.commission_rate,
            min_commission=self.min_commission,
            stamp_duty_mode=self.stamp_duty_mode,
            transfer_fee_mode=self.transfer_fee_mode,
            slippage_mode="bps",
            slippage_bps=slip,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "commission_rate": self.commission_rate,
            "min_commission": self.min_commission,
            "slippage_bps": self.slippage_bps,
            "stamp_duty_mode": self.stamp_duty_mode,
            "transfer_fee_mode": self.transfer_fee_mode,
            "lot_size": self.lot_size,
            "board_lot_rules": self.board_lot_rules,
            "participation_rate": self.participation_rate,
            "conservative_open_fraction": self.conservative_open_fraction,
            "stress_slippage_mult": self.stress_slippage_mult,
            "stress_impact_frac": self.stress_impact_frac,
            "delisted_haircut": self.delisted_haircut,
            "execution_model_version": self.execution_model_version,
            "assumptions": DEFAULT_ASSUMPTIONS,
        }


class PaperBroker:
    def __init__(self, data: MarketData, config: BrokerConfig | None = None, *, trade_id_prefix: str = "tr"):
        self.data = data
        self.config = config or BrokerConfig()
        self.cost = self.config.cost_model()
        self.trade_id_prefix = trade_id_prefix

    def _capacity(self, symbol: str, day: dt.date, remaining_qty: int) -> tuple[int, dict[str, Any]]:
        model = self.config.model
        info: dict[str, Any] = {"model": model}
        if model == str(BrokerModel.THEORETICAL_OPEN):
            return remaining_qty, info
        stats = self.data.prior_stats([symbol], day).get(symbol, {})
        if model == str(BrokerModel.CONSERVATIVE_OPEN):
            cap = int(fnum(stats.get("prev_volume")) * self.config.conservative_open_fraction)
            info["capacity_basis"] = "prev_day_volume * conservative_open_fraction (assumption; auction volume unavailable)"
        elif model == str(BrokerModel.ADV_CONSTRAINED):
            cap = int(fnum(stats.get("adv20_volume")) * self.config.participation_rate)
            info["capacity_basis"] = "ADV20 (prior 20 trading days) * participation_rate"
        elif model == str(BrokerModel.STRESS_EXECUTION):
            cap = int(fnum(stats.get("adv20_volume")) * self.config.participation_rate * 0.5)
            info["capacity_basis"] = "ADV20 * participation_rate * 0.5 with 3x slippage and extra impact"
        else:
            cap = remaining_qty
            info["capacity_basis"] = "unknown model: no cap"
        info["capacity_shares"] = max(0, cap)
        return min(remaining_qty, max(0, cap)), info

    def _fees(self, day: dt.date, side: str, open_price: float, qty: int) -> dict[str, Any]:
        """Compute execution-price and cost decomposition.

        Version semantics (both versions keep identical cash economics: cash uses
        ``effective_price``/``notional`` + explicit commission/stamp/transfer):

        * ``THEORETICAL_OPEN_V1`` (legacy): execution_price is the slippage-adjusted
          fill price; slippage is embedded in price and only reported informationally.
        * ``THEORETICAL_OPEN_V2`` (Phase 8.3.1): reference_price = execution_price =
          legal opening price (theoretical open market fill); effective_price is the
          economic price including adverse slippage/impact; slippage_cost and
          impact_cost are recorded as separate components.  The difference between
          execution_notional (at open) and effective notional is exactly the total
          execution friction, deducted once via cash flow.
        """
        version = str(self.config.execution_model_version or "THEORETICAL_OPEN_V2")
        impact_frac = self.config.stress_impact_frac if self.config.model == str(BrokerModel.STRESS_EXECUTION) else 0.0
        reference_price = quantize_price(open_price)
        base_price = quantize_price(self.cost.execution_price(open_price, side, 0.0))
        effective_price = quantize_price(self.cost.execution_price(open_price, side, impact_frac))
        execution_price = reference_price if version.endswith("_V2") else effective_price
        execution_notional = money(D(qty) * D(execution_price))
        effective_notional = money(D(qty) * D(effective_price))
        commission = money(self.cost.commission(float(effective_notional)))
        stamp = money(self.cost.stamp_duty(day, side, float(effective_notional)))
        transfer = money(self.cost.transfer_fee(day, float(effective_notional)))
        # slippage is measured from the legal open to the no-impact execution price;
        # impact is the remainder between no-impact and effective price (mutually exclusive).
        slip_cost = money(D(qty) * abs(D(base_price) - D(reference_price)))
        impact_cost = money(D(qty) * abs(D(effective_price) - D(base_price)))
        total_execution_cost = commission + stamp + transfer + slip_cost + impact_cost
        return {
            "open_price": open_price,
            "reference_price": reference_price,
            "execution_price": execution_price,
            "execution_notional": execution_notional,
            "base_price": base_price,
            "exec_price": float(effective_price),
            "effective_price": effective_price,
            "effective_notional": effective_notional,
            "notional": effective_notional,
            "commission": commission,
            "stamp_duty": stamp,
            "transfer_fee": transfer,
            "slippage_cost": slip_cost,
            "impact_cost": impact_cost,
            # backward-compatible total_cost excludes embedded slippage (V1 semantics)
            "total_fees": commission + stamp + transfer + impact_cost,
            "total_execution_cost": total_execution_cost,
            "execution_model_version": version,
            "fee_basis": "effective_notional (execution price including adverse slippage/impact)",
        }

    def _listing_days(self, symbol: str, day: dt.date) -> int:
        df = self.data.frame("stock_list")
        if df.height and {"symbol", "list_date"} <= set(df.columns):
            row = df.filter(df["symbol"] == symbol)
            if row.height:
                ld = row["list_date"].to_list()[0]
                if isinstance(ld, dt.date):
                    cal = [d for d in self.data.calendar() if ld <= d <= day]
                    return len(cal)
        return 999

    def _max_affordable_qty(
        self, *, side: str, requested_qty: int, rule: Any, day: dt.date, open_price: float, usable_cash: float
    ) -> int:
        if side != "BUY":
            return requested_qty
        aligned = rule.align_buy(requested_qty)
        if aligned <= 0:
            return 0
        # binary search largest board-lot-aligned qty whose all-in cost fits cash
        max_k = (aligned - rule.min_qty) // rule.step
        lo, hi, best = 0, max_k, -1
        while lo <= hi:
            mid = (lo + hi) // 2
            qty = rule.min_qty + mid * rule.step
            f = self._fees(day, side, open_price, qty)
            total = float(f["notional"] + f["commission"] + f["transfer_fee"])
            if total <= usable_cash + 1e-6:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return 0 if best < 0 else rule.min_qty + best * rule.step

    def execute_order(
        self,
        order: dict[str, Any],
        *,
        trading_date: dt.date,
        available_cash: float,
        frozen_remaining: float,
        position_available: int,
        position_total: int,
        today_buy_qty: int,
        fill_seq: int = 1,
    ) -> tuple[ExecutionReport, Trade | None]:
        """Simulate execution of one order at the target-day open.

        Returns an :class:`ExecutionReport` and a :class:`Trade` when any fill
        occurred.  Does not write to the database (OMS/account service do).
        """
        oid = order["order_id"]
        acc_id = order["account_id"]
        symbol = order["symbol"]
        side = order["side"]
        remaining_qty = int(order["remaining_quantity"])
        day_str = trading_date.isoformat()

        def _report(status: str, reject: str | None = None, qty: int = 0, trade: Trade | None = None, fees: dict[str, float] | None = None, detail: dict[str, Any] | None = None) -> tuple[ExecutionReport, Trade | None]:
            fees = fees or {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "slippage_cost": 0.0, "impact_cost": 0.0}
            return (
                ExecutionReport(
                    order_id=oid, trade_id=trade.trade_id if trade else None, status=status,
                    filled_quantity=qty, remaining_quantity=remaining_qty - qty,
                    average_fill_price=trade.price if trade else None, fees=fees,
                    reject_reason=reject, detail=detail or {},
                ),
                trade,
            )

        # delisting check first
        delist = self.data.delisting_status(symbol, trading_date)
        if delist == "DELISTED":
            return _report("REJECTED", RejectionReason.DELISTED, detail={"delisting_status": "DELISTED"})
        bars = self.data.stock_day(trading_date, [symbol])
        bar = bars.get(symbol)
        susp = self.data.suspension_status(symbol, trading_date, has_bar=bar is not None)
        if bar is None:
            if susp == "SUSPENDED":
                return _report("DEFERRED", RejectionReason.SUSPENDED, detail={"suspension_status": susp})
            return _report("DEFERRED", RejectionReason.MISSING_BAR, detail={"data_gap": "no bar for target date", "suspension_status": susp})
        open_px = fnum(bar.get("open"))
        # Only the target-day OPEN is known at 09:30; full-day volume/high/low/close are NOT used
        # for the fill decision. Zero-volume diagnostics belong to the data-quality step.
        if open_px <= 0:
            reason = RejectionReason.SUSPENDED if susp == "SUSPENDED" else RejectionReason.INVALID_PRICE
            status = "DEFERRED" if susp == "SUSPENDED" else "REJECTED"
            return _report(status, reason, detail={"open": open_px, "suspension_status": susp})

        stats = self.data.prior_stats([symbol], trading_date).get(symbol, {})
        prev_close = fnum(stats.get("prev_close"))
        # ex-rights reference adjustment if an ex-date corporate action falls today
        ref_price = prev_close
        for div in self.data.dividends_on(trading_date):
            if str(div.get("symbol")) == symbol:
                ref_price = ex_rights_reference_price(
                    prev_close,
                    cash_dividend_per_share=fnum(div.get("cash_dividend_per_share")),
                    bonus_shares_per_share=fnum(div.get("bonus_shares_per_share")),
                    transfer_shares_per_share=fnum(div.get("transfer_shares_per_share")),
                )
                break
        board = board_of(symbol)
        is_st = self.data.st_status(symbol, trading_date) is True
        limit_reason = theoretical_limit_reason(
            date=trading_date, symbol=symbol, board=board, is_st_known_true=is_st,
            listing_days=self._listing_days(symbol, trading_date),
            reference_price=ref_price, open_price=open_px, side=side,
        )
        if limit_reason == "limit_up" and side == "BUY":
            return _report("REJECTED", RejectionReason.LIMIT_UP, detail={"open": open_px, "reference_price": ref_price})
        if limit_reason == "limit_down" and side == "SELL":
            return _report("REJECTED", RejectionReason.LIMIT_DOWN, detail={"open": open_px, "reference_price": ref_price})

        rule = lot_rule_for(board if self.config.board_lot_rules else "main", default_lot=self.config.lot_size)
        desired = remaining_qty
        if side == "SELL":
            if position_available <= 0:
                reason = RejectionReason.T_PLUS_ONE if today_buy_qty > 0 else RejectionReason.INSUFFICIENT_POSITION
                return _report("REJECTED", reason, detail={"position_available": position_available, "today_buy": today_buy_qty})
            desired = min(desired, position_available)
            closing_all = desired >= position_total
            qty_plan = desired if closing_all else rule.align_sell_reduce(desired)
            if qty_plan <= 0:
                return _report("REJECTED", RejectionReason.LOT_SIZE, detail={"desired": desired, "rule": rule.__dict__})
        else:
            qty_plan = rule.align_buy(desired)
            if qty_plan <= 0:
                return _report("REJECTED", RejectionReason.LOT_SIZE, detail={"desired": desired, "rule": rule.__dict__})

        cap_qty, cap_info = self._capacity(symbol, trading_date, qty_plan)
        # capacity aligned down to lot rule step
        if cap_qty < qty_plan:
            if side == "BUY":
                cap_qty = rule.align_buy(cap_qty)
            else:
                if cap_qty >= position_total:
                    pass
                else:
                    cap_qty = rule.align_sell_reduce(cap_qty)
        qty = min(qty_plan, cap_qty)
        if qty <= 0:
            return _report("REJECTED", RejectionReason.LIQUIDITY, detail={"requested": remaining_qty, **cap_info})

        fees = self._fees(trading_date, side, open_px, qty)
        if side == "BUY":
            usable_cash = available_cash + frozen_remaining
            all_in = float(fees["notional"] + fees["commission"] + fees["transfer_fee"])
            if all_in > usable_cash + 1e-6:
                qty = self._max_affordable_qty(
                    side="BUY", requested_qty=qty, rule=rule, day=trading_date, open_price=open_px, usable_cash=usable_cash
                )
                if qty <= 0:
                    return _report("REJECTED", RejectionReason.INSUFFICIENT_CASH, detail={"usable_cash": usable_cash, "requested": remaining_qty, **cap_info})
                fees = self._fees(trading_date, side, open_px, qty)
        trade_id = f"{self.trade_id_prefix}_{oid}_{trading_date.strftime('%Y%m%d')}_{fill_seq}"
        trade = Trade(
            trade_id=trade_id,
            order_id=oid,
            account_id=acc_id,
            symbol=symbol,
            side=side,
            quantity=qty,
            price=float(fees["exec_price"]),
            notional=float(fees["notional"]),
            commission=float(fees["commission"]),
            stamp_duty=float(fees["stamp_duty"]),
            transfer_fee=float(fees["transfer_fee"]),
            slippage_cost=float(fees["slippage_cost"]),
            impact_cost=float(fees["impact_cost"]),
            total_cost=float(fees["total_fees"]),
            trading_date=day_str,
            executed_at=f"{day_str}T09:30:00+08:00",
            broker_model=self.config.model,
            idempotency_key=f"{oid}|{day_str}|{fill_seq}",
            reference_price=float(fees["reference_price"]),
            execution_price=float(fees["execution_price"]),
            execution_notional=float(fees["execution_notional"]),
            effective_price=float(fees["effective_price"]),
            total_execution_cost=float(fees["total_execution_cost"]),
            execution_model_version=str(fees["execution_model_version"]),
        )
        filled_all = qty >= int(order["remaining_quantity"])
        status = "FILLED" if filled_all else "PARTIALLY_FILLED"
        detail = {
            "open_price": open_px,
            "reference_price": ref_price,
            "execution_reference": fees["reference_price"],
            "execution_price": fees["execution_price"],
            "effective_price": fees["effective_price"],
            "execution_model_version": fees["execution_model_version"],
            "requested_remaining": remaining_qty,
            "filled_quantity": qty,
            "limit_check": limit_reason,
            "suspension_status": susp,
            "st_status": "TRUE" if is_st else "FALSE_OR_UNKNOWN",
            **cap_info,
            "public_data": {"open": "real", "fees": "historical statutory schedule"},
            "simulation_assumptions": DEFAULT_ASSUMPTIONS,
        }
        return _report(
            status,
            None,
            qty,
            trade,
            fees={
                "commission": float(fees["commission"]), "stamp_duty": float(fees["stamp_duty"]),
                "transfer_fee": float(fees["transfer_fee"]), "slippage_cost": float(fees["slippage_cost"]),
                "impact_cost": float(fees["impact_cost"]),
                "total_execution_cost": float(fees["total_execution_cost"]),
            },
            detail=detail,
        )
