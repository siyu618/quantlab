"""Independent reference implementation of execution/accounting primitives.

Used by the Execution Parity Framework (7.1.2) as an independent cross-check of
the shared production implementation in ``quantlab.execution`` and
``quantlab.paper`` (trading rules, fee calculator, order sizing, fill model,
portfolio accounting, corporate actions, delisting settlement).

This module intentionally duplicates the formulas in plain Decimal/float code
instead of importing the production helpers, so a bug or drift in the shared
implementation is detected rather than mirrored.  It is NOT used for live
trading; it only produces the "expected" side of parity comparisons.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MONEY_Q = Decimal("0.01")
PRICE_Q = Decimal("0.0001")
NAV_Q = Decimal("0.000001")


def _d(v: Any) -> Decimal:
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        return Decimal(repr(v))
    if v is None:
        return Decimal("0")
    return Decimal(str(v))


def _money(v: Any) -> Decimal:
    return _d(v).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def _price(v: Any) -> Decimal:
    return _d(v).quantize(PRICE_Q, rounding=ROUND_HALF_UP)


def _nav(v: Any) -> Decimal:
    return _d(v).quantize(NAV_Q, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- board / lot rules
def ref_board(symbol: str) -> str:
    s = str(symbol)
    if s.startswith(("688", "689")):
        return "star"
    if s.startswith(("300", "301")):
        return "chinext"
    if s.startswith(("8", "4", "920")):
        return "bse"
    return "main"


def ref_lot_rule(symbol: str) -> tuple[int, int, int, bool]:
    """Return (min_qty, buy_step, sell_step, sell_odd_lot_closing_only)."""
    b = ref_board(symbol)
    if b == "star":
        return 200, 1, 1, False
    if b == "bse":
        return 100, 1, 1, False
    return 100, 100, 100, True


def ref_align_buy(qty: int, symbol: str) -> int:
    mn, step, _, _ = ref_lot_rule(symbol)
    if qty < mn:
        return 0
    return mn + ((qty - mn) // step) * step


def ref_align_sell(qty: int, symbol: str, *, closing_all: bool = False) -> int:
    mn, _, step, odd_only = ref_lot_rule(symbol)
    if qty <= 0:
        return 0
    if closing_all:
        return qty
    if odd_only:
        return (qty // step) * step
    if qty < mn:
        return qty
    return mn + ((qty - mn) // step) * step


# --------------------------------------------------------------------------- fee model
def ref_stamp_sell_rate(day: dt.date) -> float:
    # sell-side stamp duty: 0.10% through 2023-08-27, 0.05% from 2023-08-28
    return 0.0005 if day >= dt.date(2023, 8, 28) else 0.0010


def ref_transfer_rate(day: dt.date) -> float:
    if day >= dt.date(2022, 4, 29):
        return 0.00001
    if day >= dt.date(2015, 8, 1):
        return 0.00002
    return 0.00006


def ref_exec_price(open_price: float, side: str, slippage_bps: float = 5.0, impact_frac: float = 0.0) -> Decimal:
    if open_price <= 0:
        return _price(open_price)
    slip = slippage_bps / 10000.0
    p = open_price * (1.0 + slip) if side == "BUY" else open_price * (1.0 - slip)
    if impact_frac:
        p = p * (1.0 + impact_frac) if side == "BUY" else p * (1.0 - impact_frac)
    return _price(max(1e-6, p))


def ref_fees(
    day: dt.date,
    side: str,
    open_price: float,
    qty: int,
    *,
    commission_rate: float = 0.0003,
    min_commission: float = 5.0,
    slippage_bps: float = 5.0,
    impact_frac: float = 0.0,
) -> dict[str, Any]:
    """Independent fee calculator matching the documented statutory schedule."""
    base = ref_exec_price(open_price, side, slippage_bps, 0.0)
    ex = ref_exec_price(open_price, side, slippage_bps, impact_frac)
    notional = _money(_d(qty) * ex)
    comm_f = round(max(min_commission, float(notional) * commission_rate), 2)
    commission = _money(comm_f)
    stamp_rate = ref_stamp_sell_rate(day) if side == "SELL" else 0.0
    stamp = _money(float(notional) * stamp_rate)
    transfer = _money(float(notional) * ref_transfer_rate(day))
    slip_cost = _money(_d(qty) * abs(base - _d(open_price)))
    impact_cost = _money(_d(qty) * abs(ex - base))
    total_fees = commission + stamp + transfer + impact_cost
    return {
        "open_price": float(open_price),
        "exec_price": ex,
        "notional": notional,
        "commission": commission,
        "stamp_duty": stamp,
        "transfer_fee": transfer,
        "slippage_cost": slip_cost,
        "impact_cost": impact_cost,
        "total_fees": total_fees,
    }


# --------------------------------------------------------------------------- order sizing
def ref_size_orders(
    *,
    targets: dict[str, float],
    positions: dict[str, int],
    prices: dict[str, float],
    equity: float,
    lot_size: int = 100,
) -> list[dict[str, Any]]:
    """Independent replication of target-weight -> order quantities."""
    tg = {str(k): float(v) for k, v in (targets or {}).items() if float(v) > 0}
    planned: list[dict[str, Any]] = []
    eq = _d(equity)
    for sym in sorted(set(tg) | set(positions)):
        w_target = tg.get(sym, 0.0)
        qty_held = int(positions.get(sym, 0))
        px_f = float(prices.get(sym) or 0.0)
        if px_f <= 0:
            continue
        px = _d(px_f)
        target_value = eq * _d(w_target)
        current_value = _d(qty_held) * px
        if w_target <= 0 and qty_held > 0:
            side, qty = "SELL", qty_held
        elif w_target > 0 and qty_held == 0:
            side, qty = "BUY", int(target_value / px)
        elif w_target > 0:
            w_cur = float(current_value / eq) if eq > 0 else 0.0
            if abs(w_target - w_cur) < 1e-6:
                continue
            delta = target_value - current_value
            if delta > 0:
                side, qty = "BUY", int(delta / px)
            else:
                side, qty = "SELL", int((-delta) / px)
        else:
            continue
        if qty <= 0:
            continue
        if side == "BUY":
            qty = ref_align_buy(qty, sym)
        else:
            closing = w_target <= 0 and qty >= qty_held
            qty = ref_align_sell(qty, sym, closing_all=closing)
            qty = min(qty, qty_held)
        if qty <= 0:
            continue
        planned.append({"symbol": sym, "side": side, "quantity": int(qty), "reference_price": float(px_f), "target_weight": w_target})
    buy_est = sum(float(_d(p["quantity"]) * _d(p["reference_price"]) * _d("1.002") + _d("5.0")) for p in planned if p["side"] == "BUY")
    budget = float(eq * _d("0.999"))
    if buy_est > budget and buy_est > 0:
        scale = budget / buy_est
        for p in planned:
            if p["side"] == "BUY":
                p["quantity"] = ref_align_buy(int(p["quantity"] * scale), p["symbol"])
    return [p for p in planned if p["quantity"] > 0]


# --------------------------------------------------------------------------- independent reference executor
class ReferenceExecutor:
    """Independent daily execution/accounting reference used for parity cross-checks."""

    def __init__(self, *, initial_capital: float = 1_000_000.0, slippage_bps: float = 5.0, commission_rate: float = 0.0003, min_commission: float = 5.0, delisted_haircut: float = 0.0):
        self.initial = _money(initial_capital)
        self.cash = self.initial
        self.positions: dict[str, int] = {}
        self.today_buy: dict[str, int] = {}
        self.last_price: dict[str, float] = {}
        self.last_valid_price: dict[str, float] = {}
        self.slippage_bps = slippage_bps
        self.commission_rate = commission_rate
        self.min_commission = min_commission
        self.haircut = delisted_haircut
        self.days: dict[str, dict[str, Any]] = {}

    # ---------------------------------------------------------------- corporate actions
    def apply_dividends(self, day: dt.date, dividends: list[dict[str, Any]], *, tax_rate: float = 0.0) -> None:
        for dv in dividends:
            sym = str(dv.get("symbol"))
            qty = self.positions.get(sym, 0)
            if qty <= 0:
                continue
            cash_ps = float(dv.get("cash_dividend_per_share") or 0.0)
            bonus = float(dv.get("bonus_shares_per_share") or 0.0)
            transfer = float(dv.get("transfer_shares_per_share") or 0.0)
            if cash_ps > 0:
                gross = _money(_d(qty) * _d(cash_ps))
                tax = _money(gross * _d(tax_rate))
                self.cash += gross - tax
            ratio = _d(bonus) + _d(transfer)
            if ratio > 0:
                add = int(_d(qty) * ratio)
                if add > 0:
                    self.positions[sym] = qty + add

    def settle_delistings(self, day: dt.date, delisted_symbols: set[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sym in sorted(delisted_symbols):
            qty = self.positions.get(sym, 0)
            if qty <= 0:
                continue
            lp = float(self.last_valid_price.get(sym) or self.last_price.get(sym) or 0.0)
            proceeds = _money(_d(qty) * _d(lp) * (_d(1) - _d(self.haircut))) if lp > 0 else _money(0)
            self.cash += proceeds
            self.positions.pop(sym, None)
            out.append({"symbol": sym, "quantity": qty, "last_price": lp, "proceeds": float(proceeds)})
        return out

    # ---------------------------------------------------------------- execution
    def start_day(self, day: dt.date) -> None:
        self.today_buy = {}

    def execute_day(self, day: dt.date, orders: list[dict[str, Any]], bars: dict[str, dict[str, Any]], *, suspended: set[str] | None = None, delisted: set[str] | None = None, prev_close: dict[str, float] | None = None, st_unknown_board_band: bool = False) -> dict[str, Any]:
        """Execute one day of orders at the open with independent fee/limit/accounting logic.

        ``orders`` are dicts with symbol/side/quantity (remaining requested).
        Returns fills, rejections and fee totals; never mutates production state.
        """
        suspended = suspended or set()
        delisted = delisted or set()
        prev_close = prev_close or {}
        fills: list[dict[str, Any]] = []
        rejections: list[dict[str, Any]] = []
        fees_total = {"commission": Decimal("0"), "stamp_duty": Decimal("0"), "transfer_fee": Decimal("0"), "slippage_cost": Decimal("0"), "impact_cost": Decimal("0")}
        for o in orders:
            sym = str(o["symbol"])
            side = str(o["side"])
            qty_req = int(o["quantity"])
            if qty_req <= 0:
                continue
            if sym in delisted:
                rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "DELISTED"})
                continue
            bar = bars.get(sym)
            if bar is None:
                rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "SUSPENDED" if sym in suspended else "MISSING_BAR"})
                continue
            open_px = float(bar.get("open") or 0.0)
            if open_px <= 0:
                rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "INVALID_PRICE"})
                continue
            # theoretical limit check (skip IPO < 10 days is caller's concern; synthetic has long history)
            pc = float(prev_close.get(sym) or 0.0)
            if pc > 0 and not st_unknown_board_band:
                pct = 0.20 if ref_board(sym) in ("star", "chinext") else (0.30 if ref_board(sym) == "bse" else 0.10)
                up = round(pc * (1.0 + pct) + 1e-9, 2)
                down = round(pc * (1.0 - pct) + 1e-9, 2)
                if side == "BUY" and open_px >= up - 1e-6:
                    rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "LIMIT_UP"})
                    continue
                if side == "SELL" and open_px <= down + 1e-6:
                    rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "LIMIT_DOWN"})
                    continue
            held = self.positions.get(sym, 0)
            if side == "SELL":
                avail = max(0, held - self.today_buy.get(sym, 0))
                if avail <= 0:
                    rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "T_PLUS_ONE" if self.today_buy.get(sym, 0) > 0 else "INSUFFICIENT_POSITION"})
                    continue
                desired = min(qty_req, avail)
                closing_all = desired >= held
                qty = ref_align_sell(desired, sym, closing_all=closing_all)
                if qty <= 0:
                    rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "LOT_SIZE"})
                    continue
            else:
                qty = ref_align_buy(qty_req, sym)
                if qty <= 0:
                    rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "LOT_SIZE"})
                    continue
            f = ref_fees(day, side, open_px, qty, commission_rate=self.commission_rate, min_commission=self.min_commission, slippage_bps=self.slippage_bps)
            if side == "BUY":
                all_in = float(f["notional"] + f["commission"] + f["transfer_fee"])
                if all_in > float(self.cash) + 1e-6:
                    # largest aligned qty affordable
                    mn, step, _, _ = ref_lot_rule(sym)
                    aligned = ref_align_buy(qty, sym)
                    max_k = max(0, (aligned - mn) // step)
                    lo, hi, best = 0, max_k, -1
                    while lo <= hi:
                        mid = (lo + hi) // 2
                        q2 = mn + mid * step
                        f2 = ref_fees(day, side, open_px, q2, commission_rate=self.commission_rate, min_commission=self.min_commission, slippage_bps=self.slippage_bps)
                        if float(f2["notional"] + f2["commission"] + f2["transfer_fee"]) <= float(self.cash) + 1e-6:
                            best = mid
                            lo = mid + 1
                        else:
                            hi = mid - 1
                    if best < 0:
                        rejections.append({"symbol": sym, "side": side, "quantity": qty_req, "reason": "INSUFFICIENT_CASH"})
                        continue
                    qty = mn + best * step
                    f = ref_fees(day, side, open_px, qty, commission_rate=self.commission_rate, min_commission=self.min_commission, slippage_bps=self.slippage_bps)
            # apply
            if side == "BUY":
                total = f["notional"] + f["commission"] + f["transfer_fee"]
                self.cash -= total
                self.positions[sym] = held + qty
                self.today_buy[sym] = self.today_buy.get(sym, 0) + qty
            else:
                net = f["notional"] - f["commission"] - f["stamp_duty"] - f["transfer_fee"]
                self.cash += net
                self.positions[sym] = held - qty
                if self.positions[sym] <= 0:
                    self.positions.pop(sym, None)
            for k in fees_total:
                fees_total[k] += f[k]
            fills.append({
                "symbol": sym, "side": side, "quantity": int(qty), "price": float(f["exec_price"]),
                "notional": float(f["notional"]), "commission": float(f["commission"]),
                "stamp_duty": float(f["stamp_duty"]), "transfer_fee": float(f["transfer_fee"]),
                "slippage_cost": float(f["slippage_cost"]), "impact_cost": float(f["impact_cost"]),
            })
            self.last_price[sym] = float(bar.get("close") or open_px)
            self.last_valid_price[sym] = self.last_price[sym]
        return {
            "fills": fills,
            "rejections": rejections,
            "fees": {
                "commission": float(_money(fees_total["commission"])),
                "stamp_duty": float(_money(fees_total["stamp_duty"])),
                "transfer_fee": float(_money(fees_total["transfer_fee"])),
                "slippage_cost": float(_money(fees_total["slippage_cost"])),
                "impact_cost": float(_money(fees_total["impact_cost"])),
                "total": float(_money(fees_total["commission"] + fees_total["stamp_duty"] + fees_total["transfer_fee"] + fees_total["impact_cost"])),
            },
        }

    # ---------------------------------------------------------------- valuation
    def mark_to_market(self, day: dt.date, bars: dict[str, dict[str, Any]]) -> dict[str, Any]:
        mv = _d(0)
        for sym, qty in self.positions.items():
            if qty <= 0:
                continue
            bar = bars.get(sym)
            if bar is not None and float(bar.get("close") or 0.0) > 0:
                px = float(bar["close"])
                self.last_valid_price[sym] = px
                self.last_price[sym] = px
            else:
                px = float(self.last_valid_price.get(sym) or self.last_price.get(sym) or 0.0)
            mv += _money(_d(qty) * _d(px))
        equity = self.cash + mv
        nav = _nav(equity / self.initial) if self.initial > 0 else Decimal("0")
        snap = {
            "date": day.isoformat(),
            "cash": float(_money(self.cash)),
            "positions": {s: int(q) for s, q in self.positions.items() if q > 0},
            "market_value": float(_money(mv)),
            "total_equity": float(_money(equity)),
            "nav": float(nav),
        }
        self.days[day.isoformat()] = snap
        return snap


def reference_levels(executor: ReferenceExecutor, day: dt.date, fills: list[dict[str, Any]], rejections: list[dict[str, Any]], fees: dict[str, Any]) -> dict[str, Any]:
    """Build L7-L10 parity levels from a reference execution day."""
    snap = executor.days.get(day.isoformat()) or executor.mark_to_market(day, {})
    return {
        "L7_FILLS": [{"symbol": f["symbol"], "side": f["side"], "quantity": int(f["quantity"]), "price": round(float(f["price"]), 4)} for f in fills],
        "L8_FEES": {k: round(float(v), 2) for k, v in fees.items() if k != "slippage_cost"} | {"slippage_cost": round(float(fees.get("slippage_cost", 0.0)), 2)},
        "L9_CASH_POSITIONS": {"available_cash": round(snap["cash"], 2), "frozen_cash": 0.0, "unsettled_cash": 0.0, "cash": round(snap["cash"], 2), "positions": snap["positions"]},
        "L10_NAV": {"nav": round(snap["nav"], 6), "total_equity": round(snap["total_equity"], 2)},
        "rejections": rejections,
    }
