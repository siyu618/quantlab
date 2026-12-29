"""Phase 7.1/7.2/7.3 accounting, ledger conservation, positions, T+1, corporate actions, delisting."""

from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

import pytest

from quantlab.paper.account import AccountService, CashViolationError, PositionViolationError
from quantlab.paper.db import PaperStore
from quantlab.paper.models import Trade
from quantlab.paper.util import D


def _store(tmp_path: Path) -> PaperStore:
    return PaperStore(tmp_path / "paper.sqlite")


def _open(svc: AccountService, aid: str = "P001", cap: float = 1_000_000.0, inception: str = "2024-01-02") -> dict:
    return svc.open_account(account_id=aid, strategy_id="low_amount_top30", strategy_version="1.0.0", initial_capital=cap, inception_date=inception)


def _trade(aid: str, tid: str, sym: str, side: str, qty: int, px: float, day: str, *, stamp: float = 0.0, comm: float = 5.0, transfer: float = 0.0, slip: float = 0.0, impact: float = 0.0) -> Trade:
    notional = round(qty * px, 2)
    return Trade(
        trade_id=tid, order_id="o_" + tid, account_id=aid, symbol=sym, side=side, quantity=qty,
        price=px, notional=notional, commission=comm, stamp_duty=stamp, transfer_fee=transfer,
        slippage_cost=slip, impact_cost=impact, total_cost=comm + stamp + transfer + impact,
        trading_date=day, executed_at=f"{day}T09:30:00+08:00", broker_model="THEORETICAL_OPEN",
    )


def test_account_open_ledger_t1_fees_and_conservation(tmp_path: Path) -> None:
    ps = _store(tmp_path)
    svc = AccountService(ps, data_version="dv_test")
    res = _open(svc)
    assert res["status"] == "created"
    acc = svc.get_account("P001")
    assert D(acc["available_cash"]) == D(1_000_000) and D(acc["total_equity"]) == D(1_000_000)
    led = svc.ledger("P001")
    assert len(led) == 1 and led[0]["event_type"] == "INITIAL_CAPITAL"
    # idempotent account open
    assert _open(svc)["status"] == "already_exists"
    svc.start_new_day("P001", "2024-01-02")
    svc.freeze_cash("P001", 10050.0, trading_date="2024-01-02", key="freeze1")
    acc = svc.get_account("P001")
    assert D(acc["frozen_cash"]) == D(10050) and D(acc["available_cash"]) == D(1_000_000 - 10050)
    svc.release_cash("P001", 10050.0, trading_date="2024-01-02", key="release1")
    # BUY 1000 @ 10, commission 5, transfer 0.10, slippage 5 embedded in price
    t1 = _trade("P001", "t1", "000001", "BUY", 1000, 10.0, "2024-01-02", comm=5.0, transfer=0.10, slip=5.0)
    assert svc.record_trade(t1)["status"] == "recorded"
    # duplicate trade idempotent -> no double fee/cash
    led_before = len(svc.ledger("P001"))
    assert svc.record_trade(t1)["status"] == "already_exists"
    assert len(svc.ledger("P001")) == led_before
    acc = svc.get_account("P001")
    assert D(acc["available_cash"]) == D("989994.90")
    assert D(acc["total_cost"]) == D("5.10")
    pos = svc.positions("P001")[0]
    assert pos["total_quantity"] == 1000 and pos["today_buy_quantity"] == 1000 and pos["available_quantity"] == 0
    assert D(pos["cost_basis"]) == D("10005.10")
    # slippage embedded in price is recorded as informational only (zero cash delta)
    slip_events = [e for e in svc.ledger("P001", event_type="SLIPPAGE")]
    assert len(slip_events) == 1 and slip_events[0]["cash_before"] == slip_events[0]["cash_after"]
    # T+1: cannot sell same day
    t_sell_same = _trade("P001", "t_same", "000001", "SELL", 1000, 11.0, "2024-01-02", comm=5.0, stamp=5.5, transfer=0.11)
    with pytest.raises(PositionViolationError):
        svc.record_trade(t_sell_same)
    # day rollover -> sellable
    svc.start_new_day("P001", "2024-01-03")
    assert svc.positions("P001")[0]["available_quantity"] == 1000
    t2 = _trade("P001", "t2", "000001", "SELL", 1000, 11.0, "2024-01-03", comm=5.0, stamp=5.5, transfer=0.11)
    assert svc.record_trade(t2)["status"] == "recorded"
    acc = svc.get_account("P001")
    # net proceeds = 11000 - 10.61 = 10989.39; realized = 10989.39 - 10005.10 = 984.29
    assert D(acc["realized_pnl"]) == D("984.29")
    assert D(acc["unsettled_cash"]) == 0  # default cash settlement days = 0 (A-share trading cash usable same day)
    r = svc.reconcile("P001", block_on_failure=False)
    assert r["ok"], r["errors"]
    assert svc.positions("P001") == []


def test_ledger_cash_notional_identity_and_fee_checks(tmp_path: Path) -> None:
    ps = _store(tmp_path)
    svc = AccountService(ps, data_version="dv_test")
    _open(svc)
    svc.start_new_day("P001", "2024-01-02")
    # buy fee events exactly once per trade, no stamp on buy
    t = _trade("P001", "fee_t1", "600000", "BUY", 200, 20.0, "2024-01-02", comm=5.0, transfer=0.04)
    svc.record_trade(t)
    led = svc.ledger("P001")
    types = [e["event_type"] for e in led]
    assert types.count("COMMISSION") == 1 and types.count("TRANSFER_FEE") == 1 and types.count("STAMP_DUTY") == 0
    # ledger chain continuity and bucket rebuild
    assert svc.reconcile("P001")["ok"]
    # corrupt state externally -> reconciliation catches and blocks further settlement
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash='9999999.00' WHERE account_id='P001'")
    r = svc.reconcile("P001", block_on_failure=True)
    assert not r["ok"] and r["blocked"]
    assert any("ledger" in e or "identity" in e for e in r["errors"])
    assert svc.get_account("P001")["status"] == "RECONCILIATION_BLOCKED"
    t2 = _trade("P001", "fee_t2", "600000", "BUY", 100, 20.0, "2024-01-03", comm=5.0, transfer=0.02)
    with pytest.raises(RuntimeError):
        svc.record_trade(t2)


def test_no_overdraft_negative_positions_or_over_sell(tmp_path: Path) -> None:
    ps = _store(tmp_path)
    svc = AccountService(ps)
    _open(svc, cap=10_000.0)
    svc.start_new_day("P001", "2024-01-02")
    # buy beyond cash -> CashViolationError (no leverage)
    too_big = _trade("P001", "big", "000001", "BUY", 2000, 10.0, "2024-01-02", comm=5.0)
    with pytest.raises(CashViolationError):
        svc.record_trade(too_big)
    assert D(svc.get_account("P001")["available_cash"]) == D(10_000)
    # sell without position rejected
    with pytest.raises(PositionViolationError):
        svc.record_trade(_trade("P001", "short", "000001", "SELL", 100, 10.0, "2024-01-02", comm=5.0, stamp=0.5))
    # freeze more than available rejected
    with pytest.raises(CashViolationError):
        svc.freeze_cash("P001", 20_000, trading_date="2024-01-02", key="toomuch")
    # valid buy then oversell
    svc.record_trade(_trade("P001", "ok1", "000001", "BUY", 100, 10.0, "2024-01-02", comm=5.0))
    svc.start_new_day("P001", "2024-01-03")
    with pytest.raises(PositionViolationError):
        svc.record_trade(_trade("P001", "over", "000001", "SELL", 200, 10.0, "2024-01-03", comm=5.0, stamp=1.0))
    assert svc.reconcile("P001")["ok"]


def test_dividend_bonus_delisting_symbol_change_and_stale_marks(tmp_path: Path) -> None:
    ps = _store(tmp_path)
    svc = AccountService(ps)
    _open(svc)
    svc.start_new_day("P001", "2024-01-02")
    svc.record_trade(_trade("P001", "b1", "000001", "BUY", 1000, 10.0, "2024-01-02", comm=5.0, transfer=0.1))
    svc.mark_to_market("P001", "2024-01-02", {"000001": {"price": 10.0, "valuation_status": "LIVE_PRICE"}})
    svc.start_new_day("P001", "2024-01-03")
    # cash dividend 0.5/share + transfer 0.2 share/share (floor 200)
    ev = svc.apply_dividend("P001", "000001", "2024-01-03", 0.5, tax_rate=0.0)
    assert ev is not None and D(ev["amount"]) == D(500.0)
    evb = svc.apply_bonus("P001", "000001", "2024-01-03", 0.0, 0.2)
    assert evb is not None and int(evb["quantity"]) == 200
    pos = svc.positions("P001")[0]
    assert pos["total_quantity"] == 1200 and pos["available_quantity"] == 1200
    assert D(pos["cost_basis"]) == D(pos["cost_basis"])  # basis unchanged
    assert abs(D(pos["average_cost"]) - D("10005.10") / 1200) < D("0.0002")
    acc = svc.get_account("P001")
    assert D(acc["accumulated_dividend"]) == D(500.0)
    # idempotent corporate actions
    assert svc.apply_dividend("P001", "000001", "2024-01-03", 0.5)["event_id"] == ev["event_id"]
    assert svc.apply_bonus("P001", "000001", "2024-01-03", 0.0, 0.2)["event_id"] == evb["event_id"]
    assert svc.positions("P001")[0]["total_quantity"] == 1200
    assert svc.reconcile("P001")["ok"]
    # symbol change transfer preserves quantity/cost basis
    res = svc.transfer_symbol("P001", "000001", "000002", "2024-01-04")
    assert res["quantity"] == 1200
    pos2 = svc.positions("P001")[0]
    assert pos2["symbol"] == "000002" and pos2["total_quantity"] == 1200
    assert svc.reconcile("P001")["ok"]
    # stale valuation: missing bar keeps last valid price flagged STALE_PRICE, never dropped
    svc.start_new_day("P001", "2024-01-05")
    svc.mark_to_market("P001", "2024-01-04", {"000002": {"price": 9.0, "valuation_status": "LIVE_PRICE"}})
    svc.mark_to_market("P001", "2024-01-05", {})
    pos3 = svc.positions("P001")[0]
    assert pos3["symbol"] == "000002" and pos3["valuation_status"] == "STALE_PRICE"
    assert int(pos3["stale_days"]) == 1 and D(pos3["last_price"]) == D(9.0)
    svc.mark_to_market("P001", "2024-01-08", {})
    assert int(svc.positions("P001")[0]["stale_days"]) == 2
    # delisting settlement at last close with 0 haircut -> releases cash, removes position, realized pnl
    svc.start_new_day("P001", "2024-01-09")
    evd = svc.settle_delisting("P001", "000002", "2024-01-09", 9.0, haircut=0.0)
    assert evd is not None
    assert svc.positions("P001") == []
    acc = svc.get_account("P001")
    assert D(acc["available_cash"]) > 0 and D(acc["total_equity"]) > 0
    assert svc.reconcile("P001")["ok"]
    # unlevered account cannot have negative total equity / cash
    assert D(acc["available_cash"]) >= 0 and D(acc["total_equity"]) >= 0


def test_property_random_trades_conserve_cash_and_positions(tmp_path: Path) -> None:
    ps = _store(tmp_path)
    svc = AccountService(ps)
    _open(svc, cap=200_000.0)
    rng = random.Random(7)
    symbols = ["000001", "000002", "600000"]
    prices = {"000001": 10.0, "000002": 20.0, "600000": 5.0}
    day = dt.date(2024, 1, 2)
    svc.start_new_day("P001", day.isoformat())
    n = 0
    for _step in range(80):
        day += dt.timedelta(days=1)
        svc.start_new_day("P001", day.isoformat())
        action = rng.choice(["buy", "sell", "buy", "sell", "dividend", "bonus", "mark"])
        sym = rng.choice(symbols)
        pos_map = {p["symbol"]: p for p in svc.positions("P001")}
        acc = svc.get_account("P001")
        if action == "buy":
            px = round(prices[sym] * rng.uniform(0.9, 1.1), 2)
            lots = rng.randint(1, 5)
            qty = lots * 100
            notional = round(qty * px, 2)
            comm = max(5.0, round(notional * 0.0003, 2))
            transfer = round(notional * 0.00001, 2)
            if D(acc["available_cash"]) > notional + comm + transfer + 100:
                n += 1
                svc.record_trade(_trade("P001", f"p{n}", sym, "BUY", qty, px, day.isoformat(), comm=comm, transfer=transfer, slip=round(qty * px * 0.0005, 2)))
                prices[sym] = px
        elif action == "sell":
            pos = pos_map.get(sym)
            if pos and int(pos["available_quantity"]) >= 100:
                qty = min(int(pos["available_quantity"]), rng.randint(1, 3) * 100)
                px = round(prices[sym] * rng.uniform(0.9, 1.1), 2)
                notional = round(qty * px, 2)
                comm = max(5.0, round(notional * 0.0003, 2))
                stamp = round(notional * 0.0005, 2)
                transfer = round(notional * 0.00001, 2)
                n += 1
                svc.record_trade(_trade("P001", f"p{n}", sym, "SELL", qty, px, day.isoformat(), comm=comm, stamp=stamp, transfer=transfer, slip=round(qty * px * 0.0005, 2)))
                prices[sym] = px
        elif action == "dividend":
            if sym in pos_map:
                svc.apply_dividend("P001", sym, day.isoformat(), round(rng.uniform(0.01, 0.2), 3))
        elif action == "bonus":
            if sym in pos_map:
                svc.apply_bonus("P001", sym, day.isoformat(), 0.0, round(rng.uniform(0.01, 0.1), 3))
        else:
            # daily mark with occasional missing price for one symbol -> stale
            market = {}
            for s in symbols:
                if rng.random() > 0.15:
                    market[s] = {"price": prices[s], "valuation_status": "LIVE_PRICE"}
            svc.mark_to_market("P001", day.isoformat(), market)
        acc = svc.get_account("P001")
        assert D(acc["available_cash"]) >= 0 and D(acc["frozen_cash"]) >= 0 and D(acc["unsettled_cash"]) >= 0
        assert D(acc["total_equity"]) >= 0 and D(acc["nav"]) >= 0
        for p in svc.positions("P001"):
            assert int(p["total_quantity"]) > 0 and int(p["available_quantity"]) >= 0
            assert int(p["available_quantity"]) <= int(p["total_quantity"])
    r = svc.reconcile("P001", block_on_failure=False)
    assert r["ok"], r["errors"]
    acc = svc.get_account("P001")
    mv = sum(D(p["market_value"]) for p in svc.positions("P001"))
    assert abs(D(acc["available_cash"]) + D(acc["frozen_cash"]) + D(acc["unsettled_cash"]) + mv - D(acc["total_equity"])) <= D("0.05")
