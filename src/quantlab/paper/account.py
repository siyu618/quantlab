"""Persistent simulated paper accounts, double-entry-style ledger and reconciliation.

Cash buckets: ``available_cash`` (usable), ``frozen_cash`` (reserved for pending
buys), ``unsettled_cash`` (sale proceeds awaiting T+1 settlement).  Total cash is
their sum; total equity = total cash + market value (no receivables, no
liabilities, no leverage).  Every state transition writes an immutable ledger
event with cash/position before/after; all money math uses ``Decimal`` and
values are persisted as canonical decimal strings.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

from quantlab.paper.db import PaperStore
from quantlab.paper.models import (
    AccountKind,
    AccountStatus,
    LedgerEventType,
    Trade,
)
from quantlab.paper.positions import (
    ensure_position,
    load_positions,
    mark_positions,
    recompute_available,
    update_position,
)
from quantlab.paper.util import PRICE_Q, D, dec_str, fnum, iso_ts, money
from quantlab.paper.util import price as quantize_price

EPS = D("0.005")


def _eid(account_id: str, key: str) -> str:
    return "ev_" + hashlib.sha256(f"{account_id}|{key}".encode()).hexdigest()[:20]


class CashViolationError(RuntimeError):
    code = "E_ACCOUNT_CASH"


class PositionViolationError(RuntimeError):
    code = "E_ACCOUNT_POSITION"


class AccountService:
    def __init__(self, store: PaperStore, *, data_version: str | None = None, cash_settlement_days: int = 0):
        self.store = store
        self.data_version = data_version
        self.cash_settlement_days = int(cash_settlement_days)

    # ------------------------------------------------------------------ helpers
    def _acc(self, con: Any, account_id: str) -> dict[str, Any]:
        row = con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
        if row is None:
            raise KeyError(f"account {account_id} not found")
        return dict(row)

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        rows = self.store.fetchall("SELECT * FROM accounts WHERE account_id=?", (account_id,))
        return rows[0] if rows else None

    def list_accounts(self, *, account_type: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM accounts"
        params: tuple[Any, ...] = ()
        if account_type:
            sql += " WHERE account_type=?"
            params = (account_type,)
        sql += " ORDER BY account_id"
        return self.store.fetchall(sql, params)

    def positions(self, account_id: str, *, include_zero: bool = False) -> list[dict[str, Any]]:
        con = self.store.connect()
        try:
            return load_positions(con, account_id, nonzero_only=not include_zero)
        finally:
            con.close()

    # ------------------------------------------------------------------ opening
    def open_account(
        self,
        *,
        account_id: str,
        strategy_id: str,
        strategy_version: str,
        initial_capital: Any = 1_000_000,
        account_type: str = str(AccountKind.PAPER),
        name: str | None = None,
        benchmark_id: str | None = None,
        strategy_content_hash: str | None = None,
        inception_date: dt.date | str | None = None,
        rebalance_frequency: str = "weekly",
        rebalance_every_n: int = 5,
        protocol_version: str | None = None,
        status: str | None = None,
        config: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        cap = money(initial_capital)
        if cap <= 0:
            raise ValueError("initial capital must be positive")
        inc = inception_date.isoformat() if isinstance(inception_date, dt.date) else inception_date
        ts = created_at or iso_ts()
        with self.store.transaction() as con:
            existing = con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
            if existing is not None:
                e = dict(existing)
                if e["strategy_id"] != strategy_id or D(e["initial_capital"]) != cap:
                    raise ValueError(
                        f"account {account_id} already exists with different strategy/capital "
                        f"({e['strategy_id']}, {e['initial_capital']} != {strategy_id}, {cap})"
                    )
                return {"account_id": account_id, "status": "already_exists", "account": e}
            st = status or (str(AccountStatus.ACTIVE) if inc is None or inc <= dt.date.today().isoformat() else str(AccountStatus.PENDING_START))
            con.execute(
                """INSERT INTO accounts (account_id, strategy_id, strategy_version, strategy_content_hash,
                   account_type, name, benchmark_id, initial_capital, currency, available_cash, total_equity,
                   nav, inception_date, current_trading_date, status, protocol_version, rebalance_frequency,
                   rebalance_every_n, config_json, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?, 'CNY', '0.00', ?, '1.000000', ?, NULL, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account_id, strategy_id, strategy_version, strategy_content_hash, account_type, name or strategy_id,
                    benchmark_id, dec_str(cap), dec_str(cap), inc, st, protocol_version,
                    rebalance_frequency, int(rebalance_every_n),
                    __import__("json").dumps(config or {}, ensure_ascii=False, sort_keys=True, default=str), ts, ts,
                ),
            )
            self._post_event(
                con, account_id, LedgerEventType.INITIAL_CAPITAL,
                trading_date=inc or ts[:10], amount=cap, av_delta=cap,
                source_event="account_open", idempotency_key=f"{account_id}|INITIAL_CAPITAL",
                effective_timestamp=ts, recorded_at=ts,
            )
        return {"account_id": account_id, "status": "created", "account": self.get_account(account_id)}

    # ------------------------------------------------------------------ ledger core
    def _post_event(
        self,
        con: Any,
        account_id: str,
        event_type: str,
        *,
        trading_date: str,
        symbol: str | None = None,
        quantity: int = 0,
        price: Any = None,
        amount: Any = 0,
        fee: Any = 0,
        av_delta: Any = 0,
        fz_delta: Any = 0,
        un_delta: Any = 0,
        order_id: str | None = None,
        trade_id: str | None = None,
        source_event: str | None = None,
        idempotency_key: str | None = None,
        effective_timestamp: str | None = None,
        recorded_at: str | None = None,
        detail: dict[str, Any] | None = None,
        apply_position_delta: bool = True,
    ) -> dict[str, Any]:
        """Append one ledger event and update account cash / position quantity atomically."""
        key = idempotency_key or f"{event_type}|{symbol}|{quantity}|{amount}|{av_delta}|{fz_delta}|{un_delta}|{trade_id}"
        eid = _eid(account_id, key)
        existing = con.execute("SELECT * FROM ledger WHERE event_id=?", (eid,)).fetchone()
        if existing is not None:
            out = dict(existing)
            out["_already_existed"] = True
            return out
        acc = self._acc(con, account_id)
        av = D(acc["available_cash"])
        fz = D(acc["frozen_cash"])
        un = D(acc["unsettled_cash"])
        cash_before = av + fz + un
        dav, dfz, dun = D(av_delta), D(fz_delta), D(un_delta)
        av_after, fz_after, un_after = av + dav, fz + dfz, un + dun
        if av_after < -EPS or fz_after < -EPS or un_after < -EPS:
            raise CashViolationError(
                f"negative cash bucket on {event_type} for {account_id}: available {av_after}, frozen {fz_after}, unsettled {un_after}"
            )
        av_after = max(av_after, D(0))
        fz_after = max(fz_after, D(0))
        un_after = max(un_after, D(0))
        cash_after = av_after + fz_after + un_after
        if cash_after < -EPS:
            raise CashViolationError(f"negative total cash on {event_type} for {account_id}: {cash_after}")

        pos_before = 0
        pos_after = 0
        if symbol is not None:
            if apply_position_delta and quantity != 0:
                pos = ensure_position(con, account_id, symbol, recorded_at)
                pos_before = int(pos["total_quantity"])
                et = str(event_type)
                if et == str(LedgerEventType.BUY):
                    if quantity <= 0:
                        raise PositionViolationError("BUY quantity must be positive")
                    total = pos_before + quantity
                    today_buy = int(pos["today_buy_quantity"]) + quantity
                    frozen_q = int(pos["frozen_quantity"])
                    avail = recompute_available(total, frozen_q, today_buy)
                    con.execute(
                        "UPDATE positions SET total_quantity=?, available_quantity=?, today_buy_quantity=?, updated_at=? WHERE account_id=? AND symbol=?",
                        (total, avail, today_buy, recorded_at or iso_ts(), account_id, symbol),
                    )
                    pos_after = total
                elif et == str(LedgerEventType.SELL):
                    if quantity >= 0:
                        raise PositionViolationError("SELL quantity must be negative")
                    sell_q = -quantity
                    avail_before = int(pos["available_quantity"])
                    if avail_before < sell_q:
                        raise PositionViolationError(
                            f"SELL {sell_q} exceeds available {avail_before} for {symbol} in {account_id}"
                        )
                    total = pos_before - sell_q
                    if total < 0:
                        raise PositionViolationError(f"SELL over position for {symbol} in {account_id}")
                    frozen_q = int(pos["frozen_quantity"])
                    today_buy = int(pos["today_buy_quantity"])
                    avail = recompute_available(total, frozen_q, today_buy)
                    con.execute(
                        "UPDATE positions SET total_quantity=?, available_quantity=?, updated_at=? WHERE account_id=? AND symbol=?",
                        (total, avail, recorded_at or iso_ts(), account_id, symbol),
                    )
                    pos_after = total
                elif et == str(LedgerEventType.BONUS_SHARE):
                    if quantity <= 0:
                        raise PositionViolationError("BONUS_SHARE quantity must be positive")
                    total = pos_before + quantity
                    con.execute(
                        "UPDATE positions SET total_quantity=?, available_quantity=available_quantity+?, updated_at=? WHERE account_id=? AND symbol=?",
                        (total, quantity, recorded_at or iso_ts(), account_id, symbol),
                    )
                    pos_after = total
                elif et == str(LedgerEventType.DELISTING_SETTLEMENT):
                    sell_q = -quantity if quantity < 0 else quantity
                    total = max(0, pos_before - sell_q)
                    frozen_q = int(pos["frozen_quantity"])
                    today_buy = int(pos["today_buy_quantity"])
                    avail = recompute_available(total, frozen_q, today_buy)
                    con.execute(
                        "UPDATE positions SET total_quantity=?, available_quantity=?, updated_at=? WHERE account_id=? AND symbol=?",
                        (total, avail, recorded_at or iso_ts(), account_id, symbol),
                    )
                    pos_after = total
                else:
                    # informational event (e.g. SLIPPAGE, MARK_TO_MARKET) does not move quantity
                    pos_after = pos_before
            else:
                prow = con.execute(
                    "SELECT total_quantity FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)
                ).fetchone()
                pos_before = pos_after = int(prow["total_quantity"]) if prow else 0

        con.execute(
            "UPDATE accounts SET available_cash=?, frozen_cash=?, unsettled_cash=?, updated_at=? WHERE account_id=?",
            (dec_str(av_after), dec_str(fz_after), dec_str(un_after), recorded_at or iso_ts(), account_id),
        )
        row = {
            "event_id": eid,
            "account_id": account_id,
            "trading_date": trading_date,
            "effective_timestamp": effective_timestamp or recorded_at or iso_ts(),
            "recorded_at": recorded_at or iso_ts(),
            "event_type": str(event_type),
            "symbol": symbol,
            "quantity": int(quantity),
            "price": None if price is None else dec_str(price, PRICE_Q),
            "amount": dec_str(amount),
            "fee": dec_str(fee),
            "cash_before": dec_str(cash_before),
            "cash_after": dec_str(cash_after),
            "position_before": int(pos_before),
            "position_after": int(pos_after),
            "order_id": order_id,
            "trade_id": trade_id,
            "source_event": source_event,
            "data_version": self.data_version,
            "idempotency_key": key,
            "detail_json": __import__("json").dumps(
                {**(detail or {}), "_deltas": {"av": format(dav, "f"), "fz": format(dfz, "f"), "un": format(dun, "f")}},
                ensure_ascii=False, sort_keys=True, default=str,
            ),
        }
        con.execute(
            """INSERT INTO ledger (event_id, account_id, trading_date, effective_timestamp, recorded_at,
               event_type, symbol, quantity, price, amount, fee, cash_before, cash_after, position_before,
               position_after, order_id, trade_id, source_event, data_version, idempotency_key, detail_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                row["event_id"], row["account_id"], row["trading_date"], row["effective_timestamp"],
                row["recorded_at"], row["event_type"], row["symbol"], row["quantity"], row["price"],
                row["amount"], row["fee"], row["cash_before"], row["cash_after"], row["position_before"],
                row["position_after"], row["order_id"], row["trade_id"], row["source_event"],
                row["data_version"], row["idempotency_key"], row["detail_json"],
            ),
        )
        return row

    def _refresh_account_aggregates(self, con: Any, account_id: str, *, now: str | None = None) -> dict[str, Any]:
        acc = self._acc(con, account_id)
        av, fz, un = D(acc["available_cash"]), D(acc["frozen_cash"]), D(acc["unsettled_cash"])
        positions = load_positions(con, account_id)
        mv = D(0)
        unreal = D(0)
        for p in positions:
            q = int(p["total_quantity"])
            lp = D(p["last_price"])
            basis = D(p["cost_basis"])
            pmv = lp * q
            mv += pmv
            unreal += pmv - basis
            con.execute(
                "UPDATE positions SET market_value=?, unrealized_pnl=? WHERE account_id=? AND symbol=?",
                (dec_str(pmv), dec_str(pmv - basis), account_id, p["symbol"]),
            )
        realized = D(acc["realized_pnl"])
        equity = av + fz + un + mv
        initial = D(acc["initial_capital"])
        cum = equity - initial
        nav = (equity / initial) if initial > 0 else D(0)
        con.execute(
            """UPDATE accounts SET market_value=?, total_equity=?, unrealized_pnl=?, cumulative_pnl=?,
               nav=?, updated_at=? WHERE account_id=?""",
            (dec_str(mv), dec_str(equity), dec_str(unreal), dec_str(cum), dec_str(nav, D("0.000001")), now or iso_ts(), account_id),
        )
        # realized includes dividends + sells + delisting; enforce identity
        identity_gap = cum - (realized + unreal)
        if abs(identity_gap) > D("0.05"):
            # keep diagnostic; reconciliation flags it (do not silently fabricate)
            con.execute(
                "UPDATE accounts SET config_json=? WHERE account_id=?",
                (acc["config_json"], account_id),
            )
        return dict(con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone())

    # ------------------------------------------------------------------ order cash freeze
    def freeze_cash(self, account_id: str, amount: Any, *, trading_date: str, key: str, order_id: str | None = None) -> dict[str, Any]:
        amt = money(amount)
        if amt <= 0:
            return {}
        with self.store.transaction() as con:
            acc = self._acc(con, account_id)
            if D(acc["available_cash"]) + EPS < amt:
                raise CashViolationError(f"insufficient available cash to freeze {amt} for {account_id}")
            return self._post_event(
                con, account_id, LedgerEventType.CASH_FREEZE, trading_date=trading_date,
                amount=0, av_delta=-amt, fz_delta=amt, order_id=order_id,
                source_event="order_freeze", idempotency_key=key, detail={"frozen_amount": dec_str(amt)},
            )

    def release_cash(self, account_id: str, amount: Any, *, trading_date: str, key: str, order_id: str | None = None) -> dict[str, Any]:
        amt = money(amount)
        if amt <= 0:
            return {}
        with self.store.transaction() as con:
            acc = self._acc(con, account_id)
            fz = D(acc["frozen_cash"])
            rel = min(amt, fz)
            if rel <= 0:
                return {}
            return self._post_event(
                con, account_id, LedgerEventType.CASH_RELEASE, trading_date=trading_date,
                amount=0, av_delta=rel, fz_delta=-rel, order_id=order_id,
                source_event="order_release", idempotency_key=key, detail={"released_amount": dec_str(rel)},
            )

    # ------------------------------------------------------------------ trades
    def record_trade(self, trade: Trade, *, slippage_cost: float | None = None, cash_settlement_days: int | None = None) -> dict[str, Any]:
        """Persist a simulated fill and post its ledger events atomically (idempotent by trade id)."""
        settle_days = self.cash_settlement_days if cash_settlement_days is None else int(cash_settlement_days)
        td = str(trade.trading_date)
        recorded = iso_ts()
        with self.store.transaction() as con:
            existing = con.execute("SELECT * FROM trades WHERE trade_id=?", (trade.trade_id,)).fetchone()
            if existing is not None:
                return {"status": "already_exists", "trade": dict(existing)}
            acc = self._acc(con, trade.account_id)
            if acc["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                raise RuntimeError(f"account {trade.account_id} is reconciliation-blocked; settlement refused")
            qty = int(trade.quantity)
            px = quantize_price(trade.price)
            notional = money(trade.notional)
            comm, stamp, transfer = money(trade.commission), money(trade.stamp_duty), money(trade.transfer_fee)
            fees = comm + stamp + transfer
            slip = money(trade.slippage_cost if slippage_cost is None else slippage_cost)
            impact = money(trade.impact_cost)
            if qty <= 0 or px <= 0 or notional <= 0:
                raise ValueError("invalid trade quantity/price/notional")
            if abs(D(trade.notional) - px * qty) > D("0.05"):
                raise ValueError("trade notional != price * quantity")
            idem = trade.idempotency_key or trade.trade_id
            trade_cols = {str(r[1]) for r in con.execute("PRAGMA table_info(trades)").fetchall()}
            exec_meta = {
                "schema": "quantlab.execution_model_trade.v2",
                "reference_price": None if trade.reference_price is None else dec_str(D(trade.reference_price), PRICE_Q),
                "execution_price": None if trade.execution_price is None else dec_str(D(trade.execution_price), PRICE_Q),
                "execution_notional": None if trade.execution_notional is None else dec_str(trade.execution_notional),
                "effective_price": None if trade.effective_price is None else dec_str(D(trade.effective_price), PRICE_Q),
                "total_execution_cost": None if trade.total_execution_cost is None else dec_str(trade.total_execution_cost),
                "execution_model_version": trade.execution_model_version or "THEORETICAL_OPEN_V1",
            }
            if {"reference_price", "execution_price", "execution_notional", "effective_price", "total_execution_cost", "execution_model_version"} <= trade_cols:
                con.execute(
                    """INSERT INTO trades (trade_id, order_id, account_id, symbol, side, quantity, price,
                       notional, commission, stamp_duty, transfer_fee, slippage_cost, impact_cost, total_cost,
                       trading_date, executed_at, broker_model, idempotency_key, meta_json,
                       reference_price, execution_price, execution_notional, effective_price,
                       total_execution_cost, execution_model_version)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        trade.trade_id, trade.order_id, trade.account_id, trade.symbol, trade.side, qty,
                        dec_str(px, PRICE_Q), dec_str(notional), dec_str(comm), dec_str(stamp),
                        dec_str(transfer), dec_str(slip), dec_str(impact), dec_str(fees + impact),
                        td, trade.executed_at, trade.broker_model, idem, None,
                        exec_meta["reference_price"], exec_meta["execution_price"], exec_meta["execution_notional"],
                        exec_meta["effective_price"], exec_meta["total_execution_cost"], exec_meta["execution_model_version"],
                    ),
                )
            else:
                # Legacy schema (no automatic migration of formal DBs): keep fields in meta_json;
                # explicit migration must be run on an isolated copy / approved apply.
                con.execute(
                    """INSERT INTO trades (trade_id, order_id, account_id, symbol, side, quantity, price,
                       notional, commission, stamp_duty, transfer_fee, slippage_cost, impact_cost, total_cost,
                       trading_date, executed_at, broker_model, idempotency_key, meta_json)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        trade.trade_id, trade.order_id, trade.account_id, trade.symbol, trade.side, qty,
                        dec_str(px, PRICE_Q), dec_str(notional), dec_str(comm), dec_str(stamp),
                        dec_str(transfer), dec_str(slip), dec_str(impact), dec_str(fees + impact),
                        td, trade.executed_at, trade.broker_model, idem,
                        __import__("json").dumps({"execution_model": exec_meta}, ensure_ascii=False, sort_keys=True),
                    ),
                )
            pos = ensure_position(con, trade.account_id, trade.symbol, recorded)
            qty_before = int(pos["total_quantity"])
            basis_before = D(pos["cost_basis"])
            rz_before = D(acc["realized_pnl"])
            total_cost_before = D(acc["total_cost"])
            if trade.side == "BUY":
                # release any frozen cash is handled by caller before/with fill via release_cash;
                # here cash must be in available_cash
                if D(acc["available_cash"]) + EPS < notional + fees:
                    raise CashViolationError(
                        f"insufficient available cash for BUY {trade.symbol}: need {notional + fees}, have {acc['available_cash']}"
                    )
                self._post_event(
                    con, trade.account_id, LedgerEventType.BUY, trading_date=td, symbol=trade.symbol,
                    quantity=qty, price=px, amount=-notional, av_delta=-notional,
                    order_id=trade.order_id, trade_id=trade.trade_id, idempotency_key=f"{idem}|BUY",
                )
                self._post_event(
                    con, trade.account_id, LedgerEventType.COMMISSION, trading_date=td, symbol=trade.symbol,
                    amount=-comm, fee=comm, av_delta=-comm, order_id=trade.order_id, trade_id=trade.trade_id,
                    idempotency_key=f"{idem}|COMMISSION",
                )
                self._post_event(
                    con, trade.account_id, LedgerEventType.TRANSFER_FEE, trading_date=td, symbol=trade.symbol,
                    amount=-transfer, fee=transfer, av_delta=-transfer, order_id=trade.order_id,
                    trade_id=trade.trade_id, idempotency_key=f"{idem}|TRANSFER_FEE",
                )
                self._post_event(
                    con, trade.account_id, LedgerEventType.SLIPPAGE, trading_date=td, symbol=trade.symbol,
                    amount=slip, fee=0, av_delta=0, order_id=trade.order_id, trade_id=trade.trade_id,
                    idempotency_key=f"{idem}|SLIPPAGE", apply_position_delta=False,
                    detail={"embedded_in_fill_price": True, "slippage_cost": dec_str(slip), "impact_cost": dec_str(impact)},
                )
                new_basis = basis_before + notional + comm + transfer
                new_avg = new_basis / D(qty_before + qty)
                update_position(
                    con, trade.account_id, trade.symbol, average_cost=new_avg, cost_basis=new_basis,
                    last_trade_date=td, entry_date=pos["entry_date"] or td, now=recorded,
                )
                realized_new = rz_before
            elif trade.side == "SELL":
                if int(pos["available_quantity"]) < qty:
                    raise PositionViolationError(
                        f"SELL {qty} exceeds T+1 available {pos['available_quantity']} for {trade.symbol}"
                    )
                if stamp == 0 and D(trade.stamp_duty) != 0:
                    raise ValueError("invalid stamp duty")
                use_unsettled = settle_days >= 1
                self._post_event(
                    con, trade.account_id, LedgerEventType.SELL, trading_date=td, symbol=trade.symbol,
                    quantity=-qty, price=px, amount=notional,
                    av_delta=0 if use_unsettled else notional, un_delta=notional if use_unsettled else 0,
                    order_id=trade.order_id, trade_id=trade.trade_id, idempotency_key=f"{idem}|SELL",
                )
                for et, amt in ((LedgerEventType.COMMISSION, comm), (LedgerEventType.STAMP_DUTY, stamp), (LedgerEventType.TRANSFER_FEE, transfer)):
                    if amt == 0 and et == LedgerEventType.STAMP_DUTY:
                        pass
                    self._post_event(
                        con, trade.account_id, et, trading_date=td, symbol=trade.symbol,
                        amount=-amt, fee=amt,
                        av_delta=0 if use_unsettled else -amt,
                        un_delta=-amt if use_unsettled else 0,
                        order_id=trade.order_id, trade_id=trade.trade_id,
                        idempotency_key=f"{idem}|{et}",
                    )
                self._post_event(
                    con, trade.account_id, LedgerEventType.SLIPPAGE, trading_date=td, symbol=trade.symbol,
                    amount=slip, fee=0, av_delta=0, order_id=trade.order_id, trade_id=trade.trade_id,
                    idempotency_key=f"{idem}|SLIPPAGE", apply_position_delta=False,
                    detail={"embedded_in_fill_price": True, "slippage_cost": dec_str(slip), "impact_cost": dec_str(impact)},
                )
                # impact cost is embedded in the fill price (like slippage); do not deduct again in cash flow
                net_proceeds = notional - fees
                sold_basis = basis_before if qty >= qty_before else basis_before * D(qty) / D(qty_before)
                remaining_basis = max(D(0), basis_before - sold_basis)
                realized = net_proceeds - sold_basis
                remaining_qty = qty_before - qty
                new_avg = (remaining_basis / D(remaining_qty)) if remaining_qty > 0 else D(0)
                update_position(
                    con, trade.account_id, trade.symbol, average_cost=new_avg, cost_basis=remaining_basis,
                    realized_pnl=D(pos["realized_pnl"]) + realized, last_trade_date=td, now=recorded,
                )
                realized_new = rz_before + realized
                if use_unsettled:
                    # impact is embedded in the fill price (like slippage); ledger unsettled credit is notional - fees
                    net_cash = notional - fees
                    settle_date = (dt.date.fromisoformat(td) + dt.timedelta(days=1)).isoformat()
                    con.execute(
                        """INSERT INTO cash_settlements (settlement_id, account_id, source_date, settle_date,
                           amount, released, trade_id, created_at) VALUES (?,?,?,?,?,0,?,?)""",
                        (
                            f"cs_{trade.trade_id}", trade.account_id, td, settle_date, dec_str(net_cash),
                            trade.trade_id, recorded,
                        ),
                    )
            else:
                raise ValueError(f"invalid trade side {trade.side}")
            total_cost = total_cost_before + fees + impact
            con.execute(
                "UPDATE accounts SET realized_pnl=?, total_cost=?, updated_at=? WHERE account_id=?",
                (dec_str(realized_new), dec_str(total_cost), recorded, trade.account_id),
            )
            self._refresh_account_aggregates(con, trade.account_id, now=recorded)
            out = dict(con.execute("SELECT * FROM trades WHERE trade_id=?", (trade.trade_id,)).fetchone())
            return {"status": "recorded", "trade": out}

    # ------------------------------------------------------------------ corporate actions
    def apply_dividend(self, account_id: str, symbol: str, ex_date: dt.date | str, cash_per_share: float, *, tax_rate: float = 0.0, idempotency_key: str | None = None) -> dict[str, Any] | None:
        if cash_per_share <= 0:
            return None
        ed = ex_date.isoformat() if isinstance(ex_date, dt.date) else str(ex_date)
        with self.store.transaction() as con:
            acc_chk = self._acc(con, account_id)
            if acc_chk["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                raise RuntimeError(f"account {account_id} is reconciliation-blocked; corporate action refused")
            prow = con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone()
            if prow is None or int(prow["total_quantity"]) <= 0:
                return None
            shares = int(prow["total_quantity"])
            gross = money(D(shares) * D(cash_per_share))
            tax = money(gross * D(tax_rate))
            net = gross - tax
            if net <= 0:
                return None
            key = idempotency_key or f"DIVIDEND|{account_id}|{symbol}|{ed}"
            acc = self._acc(con, account_id)
            ev = self._post_event(
                con, account_id, LedgerEventType.DIVIDEND, trading_date=ed, symbol=symbol,
                quantity=0, amount=net, av_delta=net, source_event="corporate_action",
                idempotency_key=key, apply_position_delta=False,
                detail={"shares_held": shares, "cash_per_share": str(cash_per_share), "gross": dec_str(gross), "tax": dec_str(tax)},
            )
            if not ev.get("_already_existed"):
                con.execute(
                    "UPDATE accounts SET realized_pnl=?, accumulated_dividend=?, updated_at=? WHERE account_id=?",
                    (
                        dec_str(D(acc["realized_pnl"]) + net),
                        dec_str(D(acc["accumulated_dividend"]) + net),
                        iso_ts(), account_id,
                    ),
                )
            self._refresh_account_aggregates(con, account_id)
            return ev

    def apply_bonus(self, account_id: str, symbol: str, ex_date: dt.date | str, bonus_per_share: float, transfer_per_share: float, *, idempotency_key: str | None = None) -> dict[str, Any] | None:
        ratio = D(bonus_per_share) + D(transfer_per_share)
        if ratio <= 0:
            return None
        ed = ex_date.isoformat() if isinstance(ex_date, dt.date) else str(ex_date)
        with self.store.transaction() as con:
            acc_chk = self._acc(con, account_id)
            if acc_chk["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                raise RuntimeError(f"account {account_id} is reconciliation-blocked; corporate action refused")
            prow = con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone()
            if prow is None or int(prow["total_quantity"]) <= 0:
                return None
            shares_before = int(prow["total_quantity"])
            add = int(D(shares_before) * ratio)  # floor share units
            if add <= 0:
                return None
            basis_before = D(prow["cost_basis"])
            key = idempotency_key or f"BONUS|{account_id}|{symbol}|{ed}"
            ev = self._post_event(
                con, account_id, LedgerEventType.BONUS_SHARE, trading_date=ed, symbol=symbol,
                quantity=add, amount=0, source_event="corporate_action", idempotency_key=key,
                detail={"shares_before": shares_before, "bonus_per_share": str(bonus_per_share), "transfer_per_share": str(transfer_per_share), "added": add},
            )
            if not ev.get("_already_existed"):
                new_total = shares_before + add
                update_position(con, account_id, symbol, average_cost=basis_before / D(new_total), cost_basis=basis_before)
            self._refresh_account_aggregates(con, account_id)
            return ev

    def settle_delisting(self, account_id: str, symbol: str, trading_date: dt.date | str, last_price: float, *, haircut: float = 0.0, idempotency_key: str | None = None) -> dict[str, Any] | None:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        lp = D(last_price)
        hc = D(haircut)
        if lp <= 0:
            hc = D(1) if haircut == 0 else hc
        with self.store.transaction() as con:
            acc_chk = self._acc(con, account_id)
            if acc_chk["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                raise RuntimeError(f"account {account_id} is reconciliation-blocked; delisting settlement refused")
            prow = con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone()
            if prow is None or int(prow["total_quantity"]) <= 0:
                return None
            shares = int(prow["total_quantity"])
            basis = D(prow["cost_basis"])
            proceeds = money(D(shares) * lp * (D(1) - hc))
            key = idempotency_key or f"DELIST|{account_id}|{symbol}|{td}"
            acc = self._acc(con, account_id)
            ev = self._post_event(
                con, account_id, LedgerEventType.DELISTING_SETTLEMENT, trading_date=td, symbol=symbol,
                quantity=-shares, price=lp, amount=proceeds, av_delta=proceeds,
                source_event="delisting", idempotency_key=key,
                detail={"shares": shares, "last_price": str(last_price), "haircut": str(haircut), "proceeds": dec_str(proceeds)},
            )
            if not ev.get("_already_existed"):
                realized = proceeds - basis
                con.execute(
                    "UPDATE positions SET realized_pnl=? WHERE account_id=? AND symbol=?",
                    (dec_str(D(prow["realized_pnl"]) + realized), account_id, symbol),
                )
                # remove the flat position row (do not silently keep zero rows)
                con.execute("DELETE FROM positions WHERE account_id=? AND symbol=? AND total_quantity<=0", (account_id, symbol))
                con.execute(
                    "UPDATE accounts SET realized_pnl=?, updated_at=? WHERE account_id=?",
                    (dec_str(D(acc["realized_pnl"]) + realized), iso_ts(), account_id),
                )
            self._refresh_account_aggregates(con, account_id)
            return ev

    def transfer_symbol(self, account_id: str, old_symbol: str, new_symbol: str, trading_date: dt.date | str, *, reason: str = "symbol_change") -> dict[str, Any]:
        """Move an entire position to a new symbol code preserving quantity/cost basis."""
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        with self.store.transaction() as con:
            old = con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, old_symbol)).fetchone()
            if old is None or int(old["total_quantity"]) <= 0:
                raise KeyError(f"no position {old_symbol} for {account_id}")
            new = ensure_position(con, account_id, new_symbol)
            if int(new["total_quantity"]) != 0:
                raise ValueError(f"target symbol {new_symbol} already has a position")
            con.execute("DELETE FROM positions WHERE account_id=? AND symbol=?", (account_id, old_symbol))
            con.execute(
                "UPDATE positions SET total_quantity=?, available_quantity=?, frozen_quantity=?, today_buy_quantity=?, average_cost=?, cost_basis=?, last_price=?, last_valid_price=?, market_value=?, entry_date=?, last_trade_date=?, valuation_status=?, updated_at=? WHERE account_id=? AND symbol=?",
                (
                    old["total_quantity"], old["available_quantity"], old["frozen_quantity"], old["today_buy_quantity"],
                    old["average_cost"], old["cost_basis"], old["last_price"], old["last_valid_price"], old["market_value"],
                    old["entry_date"], old["last_trade_date"], old["valuation_status"], iso_ts(), account_id, new_symbol,
                ),
            )
            ev = self._post_event(
                con, account_id, LedgerEventType.CORRECTION, trading_date=td, symbol=new_symbol, quantity=0,
                amount=0, source_event="symbol_change", apply_position_delta=False,
                idempotency_key=f"XFER|{account_id}|{old_symbol}|{new_symbol}",
                detail={"reason": reason, "old_symbol": old_symbol, "new_symbol": new_symbol, "quantity": int(old["total_quantity"])},
            )
            self._refresh_account_aggregates(con, account_id)
            return {"event": ev, "old_symbol": old_symbol, "new_symbol": new_symbol, "quantity": int(old["total_quantity"])}

    # ------------------------------------------------------------------ settlement / day rollover
    def settle_cash(self, account_id: str, trading_date: dt.date | str) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        released_total = D(0)
        n = 0
        with self.store.transaction() as con:
            acc_chk = self._acc(con, account_id)
            if acc_chk["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                return {"released_amount": "0.00", "n_settlements": 0, "blocked": True}
            rows = con.execute(
                "SELECT * FROM cash_settlements WHERE account_id=? AND released=0 AND settle_date<=? ORDER BY settle_date",
                (account_id, td),
            ).fetchall()
            for r in rows:
                amt = D(r["amount"])
                self._post_event(
                    con, account_id, LedgerEventType.CASH_RELEASE, trading_date=td,
                    amount=0, av_delta=amt, un_delta=-amt, trade_id=r["trade_id"],
                    source_event="t_plus_1_settlement", idempotency_key=f"SETTLE|{r['settlement_id']}",
                    detail={"settlement_id": r["settlement_id"], "source_date": r["source_date"]},
                )
                con.execute("UPDATE cash_settlements SET released=1 WHERE settlement_id=?", (r["settlement_id"],))
                released_total += amt
                n += 1
        return {"released_amount": dec_str(released_total), "n_settlements": n}

    def start_new_day(self, account_id: str, trading_date: dt.date | str) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        with self.store.transaction() as con:
            acc = self._acc(con, account_id)
            if acc["current_trading_date"] == td:
                return {"status": "already_started", "account_id": account_id, "trading_date": td}
            con.execute(
                """UPDATE positions SET today_buy_quantity=0,
                   available_quantity=MAX(0, total_quantity - frozen_quantity), updated_at=?
                   WHERE account_id=? AND total_quantity>0""",
                (iso_ts(), account_id),
            )
            status = acc["status"]
            if status == str(AccountStatus.PENDING_START):
                inc = acc["inception_date"]
                if inc is None or td >= str(inc):
                    status = str(AccountStatus.ACTIVE)
            con.execute(
                "UPDATE accounts SET current_trading_date=?, status=?, updated_at=? WHERE account_id=?",
                (td, status, iso_ts(), account_id),
            )
        return {"status": "started", "account_id": account_id, "trading_date": td}

    # ------------------------------------------------------------------ marking & snapshots
    def mark_to_market(
        self,
        account_id: str,
        trading_date: dt.date | str,
        market: dict[str, dict[str, Any]],
        *,
        trading_days_since: Any = None,
        benchmark_nav: float | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        td = trading_date.isoformat() if isinstance(trading_date, dt.date) else str(trading_date)
        ts = recorded_at or iso_ts()
        con = self.store.connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            acc = self._acc(con, account_id)
            if acc["status"] == str(AccountStatus.RECONCILIATION_BLOCKED):
                con.rollback()
                raise RuntimeError(f"account {account_id} is reconciliation-blocked; marking refused until resolved")
            mres = mark_positions(con, account_id, td, market, trading_days_since=trading_days_since, now=ts)
            positions = load_positions(con, account_id)
            mv = D(mres["market_value"])
            unreal = D(mres["unrealized_pnl"])
            av, fz, un = D(acc["available_cash"]), D(acc["frozen_cash"]), D(acc["unsettled_cash"])
            equity = av + fz + un + mv
            initial = D(acc["initial_capital"])
            nav = equity / initial if initial > 0 else D(0)
            prev = con.execute(
                "SELECT * FROM nav_history WHERE account_id=? AND trading_date<? ORDER BY trading_date DESC LIMIT 1",
                (account_id, td),
            ).fetchone()
            if prev is not None:
                prev_eq = D(prev["total_equity"])
                prev_nav = D(prev["nav"])
                daily_pnl = equity - prev_eq
                daily_ret = (nav / prev_nav - 1) if prev_nav > 0 else D(0)
                peak = max([D(r["nav"]) for r in con.execute("SELECT nav FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,)).fetchall()] + [nav])
            else:
                daily_pnl = equity - initial
                daily_ret = nav - D(1)
                peak = nav
            drawdown = (nav / peak - 1) if peak > 0 else D(0)
            # actual weights
            for p in positions:
                w = (D(p["market_value"]) / equity) if equity > 0 else D(0)
                con.execute(
                    "UPDATE positions SET actual_weight=? WHERE account_id=? AND symbol=?",
                    (dec_str(w, D("0.000001")), account_id, p["symbol"]),
                )
            realized = D(acc["realized_pnl"])
            con.execute(
                """UPDATE accounts SET market_value=?, total_equity=?, unrealized_pnl=?, realized_pnl=?,
                   daily_pnl=?, cumulative_pnl=?, nav=?, current_trading_date=?, updated_at=? WHERE account_id=?""",
                (
                    dec_str(mv), dec_str(equity), dec_str(unreal), dec_str(realized),
                    dec_str(daily_pnl), dec_str(equity - initial), dec_str(nav, D("0.000001")), td, ts, account_id,
                ),
            )
            snap = {
                "account_id": account_id, "trading_date": td, "available_cash": dec_str(av),
                "frozen_cash": dec_str(fz), "unsettled_cash": dec_str(un),
                "market_value": dec_str(mv), "total_equity": dec_str(equity), "nav": dec_str(nav, D("0.000001")),
                "daily_pnl": dec_str(daily_pnl), "daily_return": dec_str(daily_ret, D("0.000001")),
                "cumulative_pnl": dec_str(equity - initial), "cumulative_return": dec_str(nav - 1, D("0.000001")),
                "unrealized_pnl": dec_str(unreal), "realized_pnl": dec_str(realized),
                "stale_valuation_count": mres["stale_valuation_count"],
                "positions": [
                    {
                        "symbol": p["symbol"], "total_quantity": int(p["total_quantity"]),
                        "last_price": p["last_price"], "market_value": p["market_value"],
                        "average_cost": p["average_cost"], "unrealized_pnl": p["unrealized_pnl"],
                        "valuation_status": p["valuation_status"], "stale_days": int(p["stale_days"]),
                        "suspension_status": p["suspension_status"], "delisting_status": p["delisting_status"],
                        "price_as_of": p["price_as_of"], "last_valid_price": p["last_valid_price"],
                    }
                    for p in positions
                ],
            }
            existing = con.execute(
                "SELECT total_equity FROM nav_history WHERE account_id=? AND trading_date=?", (account_id, td)
            ).fetchone()
            if existing is not None:
                if abs(D(existing["total_equity"]) - equity) > D("0.01"):
                    con.rollback()
                    raise RuntimeError(
                        f"refusing to overwrite nav_history for {account_id} {td}: equity {equity} != existing {existing['total_equity']}"
                    )
            else:
                con.execute(
                    """INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash,
                       frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return,
                       benchmark_nav, drawdown, snapshot_json, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        account_id, td, dec_str(nav, D("0.000001")), dec_str(equity), dec_str(av),
                        dec_str(fz), dec_str(un), dec_str(mv), dec_str(daily_ret, D("0.000001")),
                        dec_str(daily_pnl), dec_str(nav - 1, D("0.000001")),
                        None if benchmark_nav is None else dec_str(benchmark_nav, D("0.000001")),
                        dec_str(drawdown, D("0.000001")),
                        __import__("json").dumps(snap, ensure_ascii=False, sort_keys=True, default=str), ts,
                    ),
                )
                self._post_event(
                    con, account_id, LedgerEventType.MARK_TO_MARKET, trading_date=td, amount=0,
                    idempotency_key=f"MTM|{account_id}|{td}", effective_timestamp=ts, recorded_at=ts,
                    detail={"nav": dec_str(nav, D("0.000001")), "total_equity": dec_str(equity), "market_value": dec_str(mv)},
                )
            con.commit()
            return {"account_id": account_id, "trading_date": td, "total_equity": dec_str(equity), "nav": dec_str(nav, D("0.000001")), "daily_pnl": dec_str(daily_pnl), "snapshot": snap}
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def unblock_account(self, account_id: str, *, note: str = "manual unblock after reconciliation", trading_date: str | None = None) -> dict[str, Any]:
        """Clear RECONCILIATION_BLOCKED only when reconciliation currently passes (audited correction)."""
        rec = self.reconcile(account_id, trading_date=trading_date, block_on_failure=False)
        if not rec["ok"]:
            return {"account_id": account_id, "status": "REFUSED_STILL_INCONSISTENT", "errors": rec["errors"]}
        td_event = (trading_date or iso_ts())[:10]
        with self.store.transaction() as con:
            con.execute("UPDATE accounts SET status=?, updated_at=? WHERE account_id=?", (str(AccountStatus.ACTIVE), iso_ts(), account_id))
            self._post_event(
                con, account_id, LedgerEventType.CORRECTION, trading_date=td_event, amount=0,
                source_event="reconciliation_unblock", idempotency_key=f"UNBLOCK|{account_id}|{iso_ts()}",
                apply_position_delta=False, detail={"note": note},
            )
        return {"account_id": account_id, "status": "ACTIVE", "note": note, "trading_date": td_event}

    # ------------------------------------------------------------------ reconciliation
    def reconcile(self, account_id: str, *, trading_date: str | None = None, block_on_failure: bool = False) -> dict[str, Any]:
        con = self.store.connect()
        errors: list[str] = []
        warnings: list[str] = []
        try:
            acc = self._acc(con, account_id)
            if trading_date:
                ts = trading_date
            else:
                # Default as-of = latest known ledger/trade/current date (never drops later rows when no date is given)
                cand = [str(acc["current_trading_date"])[:10]] if acc["current_trading_date"] else []
                for tbl in ("ledger", "trades"):
                    r = con.execute(f"SELECT MAX(trading_date) d FROM {tbl} WHERE account_id=?", (account_id,)).fetchone()
                    if r and r[0]:
                        cand.append(str(r[0])[:10])
                ts = max(cand) if cand else iso_ts()[:10]
            av, fz, un = D(acc["available_cash"]), D(acc["frozen_cash"]), D(acc["unsettled_cash"])
            for name, val in (("available_cash", av), ("frozen_cash", fz), ("unsettled_cash", un)):
                if val < -EPS:
                    errors.append(f"{name} negative: {val}")
            positions = load_positions(con, account_id, nonzero_only=False)
            mv = D(0)
            unreal = D(0)
            for p in positions:
                q = int(p["total_quantity"])
                if q < 0:
                    errors.append(f"negative position quantity {p['symbol']}: {q}")
                if int(p["available_quantity"]) < 0 or int(p["available_quantity"]) > q:
                    errors.append(f"invalid available quantity {p['symbol']}: {p['available_quantity']} / {q}")
                if int(p["frozen_quantity"]) < 0 or int(p["frozen_quantity"]) > q:
                    errors.append(f"invalid frozen quantity {p['symbol']}: {p['frozen_quantity']} / {q}")
                immut = recompute_available(q, int(p["frozen_quantity"]), int(p["today_buy_quantity"]))
                if immut != int(p["available_quantity"]):
                    errors.append(f"available quantity invariant broken {p['symbol']}: {p['available_quantity']} != {immut}")
                basis = D(p["cost_basis"])
                mv += D(p["last_price"]) * q
                unreal += D(p["last_price"]) * q - basis
            equity = av + fz + un + mv
            if abs(equity - D(acc["total_equity"])) > D("0.05"):
                errors.append(f"total equity identity broken: {equity} != {acc['total_equity']}")
            if abs(D(acc["market_value"]) - mv) > D("0.05"):
                errors.append(f"market value mismatch: {mv} != {acc['market_value']}")
            if abs(D(acc["unrealized_pnl"]) - unreal) > D("0.05"):
                errors.append(f"unrealized pnl mismatch: {unreal} != {acc['unrealized_pnl']}")
            cum = equity - D(acc["initial_capital"])
            if abs(cum - (D(acc["realized_pnl"]) + D(acc["unrealized_pnl"]))) > D("0.10"):
                errors.append(
                    f"cumulative pnl identity broken: {cum} != realized {acc['realized_pnl']} + unrealized {acc['unrealized_pnl']}"
                )
            if D(acc["initial_capital"]) > 0 and abs(D(acc["nav"]) - equity / D(acc["initial_capital"])) > D("0.00001"):
                errors.append(f"nav mismatch: {acc['nav']} != {equity / D(acc['initial_capital'])}")
            # ledger rebuild: bucket deltas and positions per symbol
            led_av = led_fz = led_un = D(0)
            pos_sum: dict[str, int] = {}
            events = con.execute(
                "SELECT * FROM ledger WHERE account_id=? AND trading_date<=? ORDER BY recorded_at, rowid", (account_id, ts[:10])
            ).fetchall()
            seen_keys: set[str] = set()
            trade_fee_counts: dict[str, dict[str, int]] = {}
            for e in events:
                if e["idempotency_key"] in seen_keys:
                    errors.append(f"duplicate ledger idempotency key {e['idempotency_key']}")
                seen_keys.add(e["idempotency_key"])
                det = __import__("json").loads(e["detail_json"] or "{}")
                cb, ca = D(e["cash_before"]), D(e["cash_after"])
                dl = det.get("_deltas")
                if isinstance(dl, dict):
                    led_av += D(dl.get("av", "0"))
                    led_fz += D(dl.get("fz", "0"))
                    led_un += D(dl.get("un", "0"))
                else:
                    led_av += ca - cb
                if abs((ca - cb) - (D(dl.get("av", "0")) + D(dl.get("fz", "0")) + D(dl.get("un", "0")))) > D("0.01") if isinstance(dl, dict) else False:
                    errors.append(f"ledger event {e['event_id']} cash delta != bucket delta sum")
                if e["symbol"]:
                    q = int(e["quantity"])
                    if e["event_type"] in (str(LedgerEventType.BUY), str(LedgerEventType.SELL), str(LedgerEventType.BONUS_SHARE), str(LedgerEventType.DELISTING_SETTLEMENT)):
                        pos_sum[e["symbol"]] = pos_sum.get(e["symbol"], 0) + q
                    elif e["event_type"] == str(LedgerEventType.CORRECTION) and det.get("old_symbol") and det.get("new_symbol"):
                        moved = int(det.get("quantity") or 0)
                        pos_sum[str(det["old_symbol"])] = pos_sum.get(str(det["old_symbol"]), 0) - moved
                        pos_sum[str(det["new_symbol"])] = pos_sum.get(str(det["new_symbol"]), 0) + moved
                if e["trade_id"] and e["event_type"] in (str(LedgerEventType.COMMISSION), str(LedgerEventType.STAMP_DUTY), str(LedgerEventType.TRANSFER_FEE)):
                    d = trade_fee_counts.setdefault(e["trade_id"], {"COMMISSION": 0, "STAMP_DUTY": 0, "TRANSFER_FEE": 0})
                    d[e["event_type"]] = d.get(e["event_type"], 0) + 1
            if abs(led_av - av) > D("0.05"):
                errors.append(f"ledger available cash rebuild mismatch: {led_av} != {av}")
            if abs(led_fz - fz) > D("0.05"):
                errors.append(f"ledger frozen cash rebuild mismatch: {led_fz} != {fz}")
            if abs(led_un - un) > D("0.05"):
                errors.append(f"ledger unsettled cash rebuild mismatch: {led_un} != {un}")
            # chain continuity
            prev_after = None
            for e in events:
                if prev_after is not None and abs(D(e["cash_before"]) - prev_after) > D("0.01") and e["event_type"] != str(LedgerEventType.MARK_TO_MARKET):
                    errors.append(f"ledger cash chain discontinuity at {e['event_id']}: {e['cash_before']} != {prev_after}")
                prev_after = D(e["cash_after"])
            for p in positions:
                q = int(p["total_quantity"])
                ps = pos_sum.get(p["symbol"], 0)
                if ps != q:
                    errors.append(f"ledger position rebuild mismatch {p['symbol']}: ledger {ps} != position {q}")
            for sym, q in pos_sum.items():
                if q != 0 and not any(p["symbol"] == sym for p in positions):
                    errors.append(f"ledger position {sym} qty {q} missing from positions table")
            # no duplicate trades / per-trade fee check
            dup_trades = con.execute(
                "SELECT trade_id, COUNT(*) c FROM trades WHERE account_id=? AND trading_date<=? GROUP BY trade_id HAVING c>1", (account_id, ts[:10])
            ).fetchall()
            for r in dup_trades:
                errors.append(f"duplicate trade {r['trade_id']}")
            trades = con.execute("SELECT * FROM trades WHERE account_id=? AND trading_date<=? ORDER BY trading_date, trade_id", (account_id, ts[:10])).fetchall()
            for t in trades:
                d = trade_fee_counts.get(t["trade_id"], {})
                for fee_type in ("COMMISSION", "TRANSFER_FEE"):
                    if d.get(fee_type, 0) != 1:
                        errors.append(f"trade {t['trade_id']} expected exactly one {fee_type} ledger event, got {d.get(fee_type, 0)}")
                if t["side"] == "SELL":
                    if d.get("STAMP_DUTY", 0) != 1:
                        errors.append(f"sell trade {t['trade_id']} expected one STAMP_DUTY event, got {d.get('STAMP_DUTY', 0)}")
                elif d.get("STAMP_DUTY", 0) != 0:
                    errors.append(f"buy trade {t['trade_id']} has unexpected STAMP_DUTY event")
                if t["side"] == "BUY" and D(t["stamp_duty"]) != 0:
                    errors.append(f"buy trade {t['trade_id']} charged stamp duty")
                q, px = int(t["quantity"]), D(t["price"])
                if abs(px * q - D(t["notional"])) > D("0.05"):
                    errors.append(f"trade {t['trade_id']} notional mismatch")
                if D(t["commission"]) < D("5.0") - D("0.01") and D(t["notional"]) > 0:
                    errors.append(f"trade {t['trade_id']} commission below minimum 5: {t['commission']}")
            ok = not errors
            if not ok and block_on_failure:
                con.execute(
                    "UPDATE accounts SET status=?, updated_at=? WHERE account_id=?",
                    (str(AccountStatus.RECONCILIATION_BLOCKED), iso_ts(), account_id),
                )
                con.commit()
            return {
                "account_id": account_id, "trading_date": ts, "ok": ok,
                "errors": errors, "warnings": warnings,
                "available_cash": dec_str(av), "frozen_cash": dec_str(fz), "unsettled_cash": dec_str(un),
                "market_value": dec_str(mv), "total_equity": dec_str(equity),
                "position_count": len(positions),
                "blocked": (not ok and block_on_failure),
                "checked_at": iso_ts(),
            }
        finally:
            con.close()

    def ledger(self, account_id: str, *, trading_date: str | None = None, event_type: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM ledger WHERE account_id=?"
        params: list[Any] = [account_id]
        if trading_date:
            sql += " AND trading_date=?"
            params.append(trading_date)
        if event_type:
            sql += " AND event_type=?"
            params.append(event_type)
        sql += " ORDER BY recorded_at, rowid"
        return self.store.fetchall(sql, tuple(params))

    def transactions(self, account_id: str, *, trading_date: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM trades WHERE account_id=?"
        params: list[Any] = [account_id]
        if trading_date:
            sql += " AND trading_date=?"
            params.append(trading_date)
        sql += " ORDER BY trading_date, executed_at, trade_id"
        return self.store.fetchall(sql, tuple(params))

    def performance(self, account_id: str) -> dict[str, Any]:
        acc = self.get_account(account_id)
        if acc is None:
            raise KeyError(account_id)
        hist = self.store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,))
        navs = [fnum(r["nav"]) for r in hist]
        rets = [fnum(r["daily_return"]) for r in hist]
        peaks: list[float] = []
        mdd = 0.0
        peak = 0.0
        for n in navs:
            peak = max(peak, n)
            if peak > 0:
                mdd = min(mdd, n / peak - 1.0)
            peaks.append(peak)
        return {
            "account_id": account_id,
            "n_days": len(hist),
            "first_date": hist[0]["trading_date"] if hist else None,
            "last_date": hist[-1]["trading_date"] if hist else None,
            "initial_capital": fnum(acc["initial_capital"]),
            "total_equity": fnum(acc["total_equity"]),
            "nav": fnum(acc["nav"]),
            "cumulative_return": fnum(acc["cumulative_pnl"]) / fnum(acc["initial_capital"], 1.0),
            "max_drawdown": mdd,
            "mean_daily_return": (sum(rets) / len(rets)) if rets else None,
            "n_days_sufficient_for_vol": len(rets) >= 20,
            "annualized_vol": None if len(rets) < 20 else float(__import__("statistics").stdev(rets)) * (252 ** 0.5),
            "realized_pnl": fnum(acc["realized_pnl"]),
            "unrealized_pnl": fnum(acc["unrealized_pnl"]),
            "total_cost": fnum(acc["total_cost"]),
            "accumulated_dividend": fnum(acc["accumulated_dividend"]),
            "nav_history": [
                {
                    "trading_date": r["trading_date"], "nav": fnum(r["nav"]),
                    "total_equity": fnum(r["total_equity"]), "daily_return": fnum(r["daily_return"]),
                    "daily_pnl": fnum(r["daily_pnl"]), "drawdown": fnum(r["drawdown"]),
                    "benchmark_nav": None if r["benchmark_nav"] is None else fnum(r["benchmark_nav"]),
                }
                for r in hist
            ],
        }
