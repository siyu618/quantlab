"""Order management system (OMS): targets -> orders, state machine, execution orchestration."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
from typing import Any

from quantlab.paper.account import AccountService
from quantlab.paper.broker import BrokerConfig, PaperBroker
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.models import OrderStatus, RejectionReason
from quantlab.paper.util import D, cst_dt, dec_str, fnum, iso_ts, money

TERMINAL_STATUSES = {
    str(OrderStatus.FILLED), str(OrderStatus.REJECTED), str(OrderStatus.CANCELLED), str(OrderStatus.EXPIRED)
}


class OMS:
    def __init__(
        self,
        store: PaperStore,
        service: AccountService,
        data: MarketData,
        broker_config: BrokerConfig | None = None,
        *,
        order_expiry_trading_days: int = 5,
    ):
        self.store = store
        self.service = service
        self.data = data
        self.broker_config = broker_config or BrokerConfig()
        self.broker = PaperBroker(data, self.broker_config)
        self.order_expiry_trading_days = int(order_expiry_trading_days)

    # ------------------------------------------------------------------ ids & events
    @staticmethod
    def _order_id(account_id: str, key: str) -> str:
        return "ord_" + hashlib.sha256(f"{account_id}|{key}".encode()).hexdigest()[:16]

    def _add_event(self, con: Any, order_id: str, event_type: str, detail: dict[str, Any] | None = None) -> None:
        con.execute(
            "INSERT INTO order_events (order_id, ts, event_type, detail_json) VALUES (?,?,?,?)",
            (order_id, iso_ts(), event_type, json.dumps(detail or {}, ensure_ascii=False, sort_keys=True, default=str)),
        )

    def _update_order(self, con: Any, order_id: str, **fields: Any) -> dict[str, Any]:
        sets = []
        params: list[Any] = []
        for k, v in fields.items():
            sets.append(f"{k}=?")
            params.append(v)
        sets.append("updated_at=?")
        params.append(iso_ts())
        params.append(order_id)
        con.execute(f"UPDATE orders SET {', '.join(sets)} WHERE order_id=?", tuple(params))
        return dict(con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone())

    # ------------------------------------------------------------------ order creation
    def apply_targets(
        self,
        *,
        account_id: str,
        targets: dict[str, float],
        signal_date: dt.date | str,
        target_date: dt.date | str,
        prediction_id: str | None = None,
        reference_prices: dict[str, float] | None = None,
        trading_date: str | None = None,
        source_signal: str | None = None,
        equity_override: float | None = None,
    ) -> dict[str, Any]:
        """Generate orders from target weights vs current holdings (idempotent)."""
        sd = signal_date.isoformat() if isinstance(signal_date, dt.date) else str(signal_date)
        td = target_date.isoformat() if isinstance(target_date, dt.date) else str(target_date)
        tdate = trading_date or td
        targets = {str(k): float(v) for k, v in (targets or {}).items() if float(v) > 0}
        tot = sum(targets.values())
        if tot > 1.0 + 1e-6:
            raise ValueError(f"target weights sum {tot} > 1")
        target_hash = hashlib.sha256(json.dumps(targets, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        acc = self.service.get_account(account_id)
        if acc is None:
            raise KeyError(account_id)
        positions = {p["symbol"]: p for p in self.service.positions(account_id)}
        # Sizing equity is the last marked equity (previous trading day); on an ex-dividend date the
        # temporary cash credit before positions are re-marked must not inflate target sizing.
        equity = fnum(equity_override) if equity_override is not None else fnum(acc["total_equity"])
        # no-churn: identical adjacent target => carry positions, generate no orders
        if acc["last_target_hash"] == target_hash and acc["last_target_json"]:
            with self.store.transaction() as con:
                con.execute(
                    "UPDATE accounts SET last_rebalance_signal_date=?, updated_at=? WHERE account_id=?",
                    (sd, iso_ts(), account_id),
                )
                self._add_event(con, f"carry_{account_id}_{sd}", "NO_CHURN", {"target_hash": target_hash, "signal_date": sd})
            return {"status": "carry_no_orders", "target_hash": target_hash, "orders": [], "n_orders": 0}

        prices = reference_prices or self._reference_prices(set(targets) | set(positions), dt.date.fromisoformat(sd))
        from quantlab.execution.rules import board_of, lot_rule_for

        planned: list[dict[str, Any]] = []
        for sym in sorted(set(targets) | set(positions)):
            w_target = targets.get(sym, 0.0)
            pos = positions.get(sym)
            qty_held = int(pos["total_quantity"]) if pos else 0
            px = fnum(prices.get(sym)) or (fnum(pos["last_price"]) if pos else 0.0)
            if px <= 0:
                if w_target <= 0 and qty_held > 0:
                    px = fnum(pos["last_price"]) if pos else 0.0
                if px <= 0:
                    continue
            target_value = D(equity) * D(w_target)
            current_value = D(qty_held) * D(px)
            if w_target <= 0 and qty_held > 0:
                side, qty = "SELL", qty_held
            elif w_target > 0 and qty_held == 0:
                side, qty = "BUY", int(target_value / D(px))
            elif w_target > 0:
                w_cur = float(current_value / D(equity)) if equity > 0 else 0.0
                if abs(w_target - w_cur) < 1e-6:
                    continue
                delta_val = target_value - current_value
                if delta_val > 0:
                    side, qty = "BUY", int(delta_val / D(px))
                else:
                    side, qty = "SELL", int((-delta_val) / D(px))
            else:
                continue
            if qty <= 0:
                continue
            rule = lot_rule_for(board_of(sym) if self.broker_config.board_lot_rules else "main", default_lot=self.broker_config.lot_size)
            if side == "BUY":
                qty = rule.align_buy(qty)
            else:
                closing = w_target <= 0 and qty >= qty_held
                qty = qty if closing else rule.align_sell_reduce(qty)
                qty = min(qty, qty_held)
            if qty <= 0:
                continue
            planned.append({"sym": sym, "side": side, "qty": qty, "px": float(px), "w_target": w_target, "rule": rule})
        # Scale BUY quantities to the available equity budget including fee buffer so
        # full-invested equal-weight targets do not systematically over-request cash.
        buy_est = sum(
            float(D(p["qty"]) * D(p["px"]) * D("1.002") + D("5.0")) for p in planned if p["side"] == "BUY"
        )
        budget = float(D(equity) * D("0.999"))
        if buy_est > budget and buy_est > 0:
            scale = budget / buy_est
            for p in planned:
                if p["side"] == "BUY":
                    p["qty"] = p["rule"].align_buy(int(p["qty"] * scale))
        planned = [p for p in planned if p["qty"] > 0]
        created: list[dict[str, Any]] = []
        new_flags: dict[str, bool] = {}
        for p in planned:
            sym, side, qty, px, w_target = p["sym"], p["side"], p["qty"], p["px"], p["w_target"]
            key = f"{sd}|{td}|{sym}|{side}|{qty}|{prediction_id or source_signal or ''}"
            oid = self._order_id(account_id, key)
            idem = hashlib.sha256(f"{account_id}|{key}".encode()).hexdigest()
            order, is_new = self._create_order(
                account_id=account_id, order_id=oid, idempotency_key=idem, prediction_id=prediction_id,
                symbol=sym, side=side, qty=qty, reference_price=float(px), target_weight=w_target,
                trading_date=tdate, target_execution_time=iso_ts(cst_dt(dt.date.fromisoformat(td), dt.time(9, 30))),
                source_signal=source_signal or prediction_id, model=self.broker_config.model,
            )
            created.append(order)
            new_flags[oid] = is_new
        # freeze cash for newly created buy orders (pro-rata across buys to fit available cash)
        buys = [o for o in created if o["side"] == "BUY" and new_flags.get(o["order_id"])]
        acc = self.service.get_account(account_id)
        avail = fnum(acc["available_cash"])
        ests: dict[str, float] = {}
        for o in buys:
            ref = fnum(o["reference_price"])
            ests[o["order_id"]] = float(money(D(o["requested_quantity"]) * D(ref) * D("1.002") + D("5.0")))
        total_est = sum(ests.values())
        for o in buys:
            oid = o["order_id"]
            est = ests.get(oid, 0.0)
            alloc = est if total_est <= avail + 1e-6 else avail * (est / total_est if total_est > 0 else 0)
            alloc = float(money(max(0.0, alloc)))
            meta = {"freeze_total": alloc, "frozen_outstanding": 0.0, "freeze_released": 0.0}
            if alloc > 0:
                try:
                    self.service.freeze_cash(account_id, alloc, trading_date=tdate, key=f"FREEZE|{oid}", order_id=oid)
                    meta["frozen_outstanding"] = alloc
                except Exception:  # noqa: BLE001
                    meta["freeze_total"] = 0.0
            with self.store.transaction() as con:
                self._update_order(con, oid, meta_json=json.dumps(meta, sort_keys=True), status=str(OrderStatus.SUBMITTED), submitted_at=iso_ts())
                self._add_event(con, oid, "SUBMITTED", {"frozen_amount": meta["frozen_outstanding"]})
        with self.store.transaction() as con:
            con.execute(
                "UPDATE accounts SET last_target_hash=?, last_target_json=?, last_rebalance_signal_date=?, updated_at=? WHERE account_id=?",
                (target_hash, json.dumps(targets, sort_keys=True), sd, iso_ts(), account_id),
            )
        return {"status": "orders_generated", "target_hash": target_hash, "n_orders": len(created), "orders": created}

    def _reference_prices(self, symbols: set[str], signal_date: dt.date) -> dict[str, float]:
        bars = self.data.stock_day(signal_date, sorted(symbols))
        return {s: fnum(b.get("close")) for s, b in bars.items()}

    def _create_order(
        self, *, account_id: str, order_id: str, idempotency_key: str, prediction_id: str | None,
        symbol: str, side: str, qty: int, reference_price: float, target_weight: float,
        trading_date: str, target_execution_time: str, source_signal: str | None, model: str,
    ) -> tuple[dict[str, Any], bool]:
        with self.store.transaction() as con:
            existing = con.execute("SELECT * FROM orders WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing is not None:
                return dict(existing), False
            ts = iso_ts()
            con.execute(
                """INSERT INTO orders (order_id, account_id, prediction_id, symbol, side, requested_quantity,
                   filled_quantity, remaining_quantity, reference_price, average_fill_price, order_type,
                   submitted_at, target_execution_time, status, reject_reason, cost, source_signal,
                   idempotency_key, trading_date, broker_model, target_weight, meta_json, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,0,?,?,NULL,'MARKET_OPEN',?,?,?,NULL,'0.00',?,?,?,?,?,?,?,?)""",
                (
                    order_id, account_id, prediction_id, symbol, side, int(qty), int(qty),
                    format(D(reference_price).quantize(D("0.0001")), "f"),
                    ts, target_execution_time, str(OrderStatus.VALIDATED), source_signal, idempotency_key,
                    trading_date, model, dec_str(D(target_weight), D("0.000001")),
                    json.dumps({"freeze_total": 0.0, "frozen_outstanding": 0.0, "freeze_released": 0.0}), ts, ts,
                ),
            )
            self._add_event(con, order_id, "CREATED", {"symbol": symbol, "side": side, "quantity": int(qty)})
            return dict(con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()), True

    # ------------------------------------------------------------------ execution
    def execute_order(self, order_id: str, *, trading_date: dt.date | str) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        day = dt.date.fromisoformat(td)
        order = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
        if order is None:
            raise KeyError(order_id)
        if order["status"] in TERMINAL_STATUSES:
            return {"order_id": order_id, "status": "already_terminal", "order": order}
        if td < str(order["trading_date"]):
            return {"order_id": order_id, "status": "not_due_yet", "order": order, "reason": f"order trading_date {order['trading_date']} > {td}"}
        # Crash-recovery guard: if trades already exist for this order+date, repair order state from
        # them and do NOT submit a second fill (idempotent settlement).
        existing_trades = self.store.fetchall(
            "SELECT * FROM trades WHERE order_id=? AND trading_date=? ORDER BY trade_id", (order_id, td)
        )
        if existing_trades:
            repaired = self._repair_order_from_trades(order_id, td, existing_trades)
            return {"order_id": order_id, "status": "already_attempted_today_repaired", "order": repaired, "repaired": True}
        if order["status"] == str(OrderStatus.CREATED):
            # validate & submit lazily
            with self.store.transaction() as con:
                self._update_order(con, order_id, status=str(OrderStatus.SUBMITTED), submitted_at=iso_ts())
                self._add_event(con, order_id, "SUBMITTED", {})
            order = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
        acc = self.service.get_account(order["account_id"])
        if acc is None:
            raise KeyError(order["account_id"])
        if acc["status"] == "RECONCILIATION_BLOCKED":
            report, _ = self._reject_and_release(order, td, RejectionReason.RECONCILIATION_BLOCKED, {"account_status": acc["status"]})
            return report
        positions = {p["symbol"]: p for p in self.service.positions(order["account_id"], include_zero=True)}
        pos = positions.get(order["symbol"])
        meta = json.loads(order["meta_json"] or "{}")
        frozen_out = fnum(meta.get("frozen_outstanding"))
        # attempt-once-per-trading-date guard stored in trading-date semantics (not UTC event dates)
        if meta.get("last_attempt_date") == td and order["status"] in (str(OrderStatus.DEFERRED), str(OrderStatus.PARTIALLY_FILLED)):
            return {"order_id": order_id, "status": "already_attempted_today", "order": order}
        fill_seq = int(self.store.scalar("SELECT COUNT(*) FROM trades WHERE order_id=?", (order_id,)) or 0) + 1
        meta["last_attempt_date"] = td
        report, trade = self.broker.execute_order(
            order, trading_date=day,
            available_cash=fnum(acc["available_cash"]),
            frozen_remaining=frozen_out,
            position_available=int(pos["available_quantity"]) if pos else 0,
            position_total=int(pos["total_quantity"]) if pos else 0,
            today_buy_qty=int(pos["today_buy_quantity"]) if pos else 0,
            fill_seq=fill_seq,
        )
        with self.store.transaction() as con:
            self._add_event(con, order_id, "EXECUTION_REPORT", report.to_dict())
        if trade is not None:
            # release frozen cash needed for the buy before ledger settlement
            needed = float(trade.notional + trade.commission + trade.transfer_fee + trade.impact_cost)
            release = min(frozen_out, needed)
            if release > 0:
                self.service.release_cash(
                    order["account_id"], release, trading_date=td,
                    key=f"REL|{order_id}|{trade.trade_id}", order_id=order_id,
                )
                meta["frozen_outstanding"] = round(max(0.0, frozen_out - release), 2)
                meta["freeze_released"] = round(fnum(meta.get("freeze_released")) + release, 2)
            self.service.record_trade(trade)
            new_filled = int(order["filled_quantity"]) + int(trade.quantity)
            new_remaining = int(order["requested_quantity"]) - new_filled
            prev_avg = fnum(order["average_fill_price"])
            prev_filled_qty = int(order["filled_quantity"])
            if prev_filled_qty + int(trade.quantity) > 0:
                avg_px = (prev_avg * prev_filled_qty + trade.price * int(trade.quantity)) / (prev_filled_qty + int(trade.quantity))
            else:
                avg_px = trade.price
            new_cost = fnum(order["cost"]) + trade.total_cost
            status = str(OrderStatus.FILLED) if new_remaining <= 0 else str(OrderStatus.PARTIALLY_FILLED)
            if new_remaining <= 0:
                status = str(OrderStatus.FILLED)
            if status in TERMINAL_STATUSES and fnum(meta.get("frozen_outstanding")) > 0:
                rem = fnum(meta.get("frozen_outstanding"))
                self.service.release_cash(order["account_id"], rem, trading_date=td, key=f"RELFINAL|{order_id}", order_id=order_id)
                meta["frozen_outstanding"] = 0.0
                meta["freeze_released"] = round(fnum(meta.get("freeze_released")) + rem, 2)
            with self.store.transaction() as con:
                self._update_order(
                    con, order_id, filled_quantity=new_filled, remaining_quantity=new_remaining,
                    average_fill_price=format(D(avg_px).quantize(D("0.0001")), "f"),
                    status=status, cost=dec_str(new_cost), meta_json=json.dumps(meta, sort_keys=True),
                )
                self._add_event(con, order_id, status, {"trade_id": trade.trade_id, "quantity": trade.quantity, "price": trade.price})
            out = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
            return {"order_id": order_id, "status": status, "order": out, "trade_id": trade.trade_id, "filled_quantity": int(trade.quantity), "detail": report.detail}
        # no fill
        status = report.status
        if status in TERMINAL_STATUSES:
            if fnum(meta.get("frozen_outstanding")) > 0:
                rem = fnum(meta.get("frozen_outstanding"))
                self.service.release_cash(order["account_id"], rem, trading_date=td, key=f"RELFINAL|{order_id}", order_id=order_id)
                meta["frozen_outstanding"] = 0.0
            with self.store.transaction() as con:
                self._update_order(
                    con, order_id, status=status, reject_reason=report.reject_reason,
                    meta_json=json.dumps(meta, sort_keys=True),
                )
                self._add_event(con, order_id, status, {"reject_reason": report.reject_reason, "detail": report.detail})
        else:
            # DEFERRED: keep order open with remaining quantity and frozen cash
            with self.store.transaction() as con:
                self._update_order(
                    con, order_id, status=str(OrderStatus.DEFERRED), reject_reason=report.reject_reason,
                    meta_json=json.dumps(meta, sort_keys=True),
                )
                self._add_event(con, order_id, "DEFERRED", {"reason": report.reject_reason, "detail": report.detail})
        out = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
        return {"order_id": order_id, "status": report.status, "order": out, "reject_reason": report.reject_reason, "detail": report.detail}

    def _repair_order_from_trades(self, order_id: str, td: str, trades: list[dict[str, Any]]) -> dict[str, Any]:
        order = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
        if order is None or order["status"] in TERMINAL_STATUSES:
            return order or {}
        filled = sum(int(t["quantity"]) for t in trades)
        remaining = max(0, int(order["requested_quantity"]) - int(order["filled_quantity"]) - filled)
        total_filled = int(order["filled_quantity"]) + filled
        prev_avg = fnum(order["average_fill_price"])
        prev_filled = int(order["filled_quantity"])
        avg = ((prev_avg * prev_filled + sum(fnum(t["price"]) * int(t["quantity"]) for t in trades)) / total_filled) if total_filled > 0 else 0.0
        cost = fnum(order["cost"]) + sum(fnum(t["total_cost"]) for t in trades)
        meta = json.loads(order["meta_json"] or "{}")
        status = str(OrderStatus.FILLED) if remaining <= 0 else str(OrderStatus.PARTIALLY_FILLED)
        # Recompute outstanding frozen cash from ledger release events for this order so a crash
        # after release can never release the same frozen cash twice.
        freeze_total = fnum(meta.get("freeze_total"))
        released = 0.0
        for ev in self.store.fetchall(
            "SELECT detail_json FROM ledger WHERE account_id=? AND order_id=? AND event_type='CASH_RELEASE'",
            (order["account_id"], order_id),
        ):
            try:
                released += fnum(json.loads(ev["detail_json"] or "{}").get("released_amount"))
            except Exception:  # noqa: BLE001
                continue
        outstanding = max(0.0, round(freeze_total - released, 2))
        if remaining <= 0 and outstanding > 0:
            with contextlib.suppress(Exception):
                self.service.release_cash(order["account_id"], outstanding, trading_date=td, key=f"RELFINAL|{order_id}", order_id=order_id)
            outstanding = 0.0
        meta["frozen_outstanding"] = outstanding
        meta["last_attempt_date"] = td
        with self.store.transaction() as con:
            self._update_order(
                con, order_id, filled_quantity=total_filled, remaining_quantity=remaining,
                average_fill_price=format(D(avg).quantize(D("0.0001")), "f") if total_filled > 0 else order["average_fill_price"],
                status=status, cost=dec_str(cost), meta_json=json.dumps(meta, sort_keys=True),
            )
            self._add_event(con, order_id, "REPAIRED_FROM_TRADES", {"trading_date": td, "repaired_fills": filled, "status": status})
        return self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))

    def _reject_and_release(self, order: dict[str, Any], td: str, reason: str, detail: dict[str, Any]) -> tuple[dict[str, Any], None]:
        meta = json.loads(order["meta_json"] or "{}")
        rem = fnum(meta.get("frozen_outstanding"))
        if rem > 0:
            self.service.release_cash(order["account_id"], rem, trading_date=td, key=f"RELFINAL|{order['order_id']}", order_id=order["order_id"])
            meta["frozen_outstanding"] = 0.0
        with self.store.transaction() as con:
            self._update_order(con, order["order_id"], status=str(OrderStatus.REJECTED), reject_reason=str(reason), meta_json=json.dumps(meta, sort_keys=True))
            self._add_event(con, order["order_id"], "REJECTED", {"reason": str(reason), **detail})
        return {"order_id": order["order_id"], "status": "REJECTED", "reject_reason": str(reason)}, None

    def execute_pending_orders(self, *, trading_date: dt.date | str, account_id: str | None = None) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        sql = "SELECT * FROM orders WHERE status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED') AND trading_date<=?"
        params: list[Any] = [td]
        if account_id:
            sql += " AND account_id=?"
            params.append(account_id)
        sql += " ORDER BY account_id, CASE side WHEN 'SELL' THEN 0 ELSE 1 END, symbol, order_id"
        orders = self.store.fetchall(sql, tuple(params))
        # Release per-order buy cash reservations into the account's available cash before
        # sequential execution so every order sees the account's true remaining cash (the
        # frozen bucket is only a submission-time reservation, not a per-order spending cap).
        for aid in sorted({o["account_id"] for o in orders}):
            self._release_buy_freezes_for_execution(aid, td)
        results = []
        for o in orders:
            fresh = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (o["order_id"],))
            if fresh is None:
                continue
            if fresh["status"] not in ("CREATED", "VALIDATED", "SUBMITTED", "PARTIALLY_FILLED", "DEFERRED"):
                results.append({"order_id": fresh["order_id"], "account_id": fresh["account_id"], "symbol": fresh["symbol"], "side": fresh["side"], "status": "already_terminal", "reject_reason": fresh.get("reject_reason")})
                continue
            res = self.execute_order(fresh["order_id"], trading_date=td)
            results.append({"order_id": fresh["order_id"], "account_id": fresh["account_id"], "symbol": fresh["symbol"], "side": fresh["side"], "status": res.get("status"), "reject_reason": res.get("reject_reason")})
        return {"trading_date": td, "n_orders": len(orders), "results": results}

    def _release_buy_freezes_for_execution(self, account_id: str, td: str) -> None:
        """Move pending BUY order reservations back to available cash for sequential execution."""
        open_orders = self.store.fetchall(
            """SELECT * FROM orders WHERE account_id=? AND side='BUY' AND trading_date<=?
               AND status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED')""",
            (account_id, td),
        )
        for o in open_orders:
            meta = json.loads(o["meta_json"] or "{}")
            rem = fnum(meta.get("frozen_outstanding"))
            if rem <= 0:
                continue
            with contextlib.suppress(Exception):
                self.service.release_cash(account_id, rem, trading_date=td, key=f"RELUNFREEZE|{o['order_id']}|{td}", order_id=o["order_id"])
            meta["frozen_outstanding"] = 0.0
            meta["freeze_released"] = round(fnum(meta.get("freeze_released")) + rem, 2)
            with self.store.transaction() as con:
                self._update_order(con, o["order_id"], meta_json=json.dumps(meta, sort_keys=True))
                self._add_event(con, o["order_id"], "CASH_UNFROZEN_FOR_EXECUTION", {"released": rem, "trading_date": td})

    def expire_old_orders(self, *, trading_date: dt.date | str) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        day = dt.date.fromisoformat(td)
        open_orders = self.store.fetchall(
            "SELECT * FROM orders WHERE status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED')"
        )
        expired = []
        for o in open_orders:
            od = dt.date.fromisoformat(o["trading_date"])
            age = len([d for d in self.data.calendar() if od <= d <= day]) - 1 if self.data.calendar() else (day - od).days
            if age > self.order_expiry_trading_days:
                meta = json.loads(o["meta_json"] or "{}")
                rem = fnum(meta.get("frozen_outstanding"))
                if rem > 0:
                    self.service.release_cash(o["account_id"], rem, trading_date=td, key=f"RELFINAL|{o['order_id']}", order_id=o["order_id"])
                    meta["frozen_outstanding"] = 0.0
                with self.store.transaction() as con:
                    self._update_order(con, o["order_id"], status=str(OrderStatus.EXPIRED), meta_json=json.dumps(meta, sort_keys=True))
                    self._add_event(con, o["order_id"], "EXPIRED", {"age_trading_days": age})
                expired.append(o["order_id"])
        return {"expired": expired, "n_expired": len(expired)}

    def cancel_open_orders(self, account_id: str, *, trading_date: str, reason: str = "superseded_by_new_target", keep_prediction_id: str | None = None) -> list[str]:
        orders = self.store.fetchall(
            "SELECT * FROM orders WHERE account_id=? AND status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED')",
            (account_id,),
        )
        if keep_prediction_id is not None:
            orders = [o for o in orders if o.get("prediction_id") != keep_prediction_id]
        cancelled = []
        for o in orders:
            meta = json.loads(o["meta_json"] or "{}")
            rem = fnum(meta.get("frozen_outstanding"))
            if rem > 0:
                self.service.release_cash(account_id, rem, trading_date=trading_date, key=f"RELFINAL|{o['order_id']}", order_id=o["order_id"])
                meta["frozen_outstanding"] = 0.0
            with self.store.transaction() as con:
                self._update_order(con, o["order_id"], status=str(OrderStatus.CANCELLED), reject_reason=reason, meta_json=json.dumps(meta, sort_keys=True))
                self._add_event(con, o["order_id"], "CANCELLED", {"reason": reason})
            cancelled.append(o["order_id"])
        return cancelled

    # ------------------------------------------------------------------ queries
    def list_orders(self, *, account_id: str | None = None, status: str | None = None, trading_date: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM orders WHERE 1=1"
        params: list[Any] = []
        if account_id:
            sql += " AND account_id=?"
            params.append(account_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        if trading_date:
            sql += " AND trading_date=?"
            params.append(trading_date)
        sql += " ORDER BY trading_date, account_id, order_id"
        return self.store.fetchall(sql, tuple(params))

    def rejected_orders(self, *, account_id: str | None = None) -> list[dict[str, Any]]:
        return self.list_orders(account_id=account_id, status=str(OrderStatus.REJECTED))

    def order_detail(self, order_id: str) -> dict[str, Any]:
        o = self.store.fetchone("SELECT * FROM orders WHERE order_id=?", (order_id,))
        if o is None:
            raise KeyError(order_id)
        events = self.store.fetchall("SELECT * FROM order_events WHERE order_id=? ORDER BY event_id", (order_id,))
        trades = self.store.fetchall("SELECT * FROM trades WHERE order_id=? ORDER BY executed_at", (order_id,))
        return {"order": o, "events": events, "trades": trades}

    def list_trades(self, *, account_id: str | None = None, trading_date: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM trades WHERE 1=1"
        params: list[Any] = []
        if account_id:
            sql += " AND account_id=?"
            params.append(account_id)
        if trading_date:
            sql += " AND trading_date=?"
            params.append(trading_date)
        sql += " ORDER BY trading_date, executed_at, trade_id"
        return self.store.fetchall(sql, tuple(params))
