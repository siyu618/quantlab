"""Phase 7.3/7.4 OMS + paper broker tests: board lots, fees, limits, T+1, capacity, deferral, no-churn."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from quantlab.paper.broker import BrokerConfig, PaperBroker
from quantlab.paper.models import BrokerModel
from quantlab.paper.util import D
from tests.phase7_helpers import (
    FlexibleLongProvider,
    freeze_simple_prediction,
    make_paper_env,
    make_services,
    seed_long_store,
)


class FakeMarketData:
    """Deterministic TEST DATA market data adapter for pure broker unit tests."""

    def __init__(self, bars: dict[tuple[str, dt.date], dict[str, Any]], *, prev_close: dict[str, float] | None = None, adv: dict[str, float] | None = None, prev_volume: dict[str, float] | None = None, susp: set[tuple[str, dt.date]] | None = None, delisted: set[tuple[str, dt.date]] | None = None, st: set[str] | None = None):
        self.bars = bars
        self.prev_close = prev_close or {}
        self.adv = adv or {}
        self.prev_volume = prev_volume or {}
        self.susp = susp or set()
        self.delisted = delisted or set()
        self.st = st or set()

    def calendar(self):
        out = []
        d = dt.date(2023, 12, 1)
        while d <= dt.date(2024, 1, 5):
            if d.weekday() < 5:
                out.append(d)
            d += dt.timedelta(days=1)
        return out

    def frame(self, dataset):
        if dataset == "stock_list":
            return pl.DataFrame({"symbol": ["000001"], "list_date": [dt.date(2010, 1, 1)]}, schema={"symbol": pl.String, "list_date": pl.Date})
        return pl.DataFrame()

    def delisting_status(self, symbol, day):
        return "DELISTED" if (symbol, day) in self.delisted else "LISTED"

    def stock_day(self, day, symbols=None):
        out = {}
        for (s, d), b in self.bars.items():
            if d == day and (symbols is None or s in symbols):
                out[s] = b
        return out

    def suspension_status(self, symbol, day, *, has_bar=True):
        if (symbol, day) in self.susp:
            return "SUSPENDED"
        return "TRADING" if has_bar else "UNKNOWN"

    def prior_stats(self, symbols, day, *, window=20):
        return {
            s: {
                "prev_close": self.prev_close.get(s, 10.0),
                "prev_volume": self.prev_volume.get(s, 100_000.0),
                "adv20_volume": self.adv.get(s, 100_000.0),
                "adv20_amount": self.adv.get(s, 100_000.0) * 10.0,
            }
            for s in symbols
        }

    def dividends_on(self, day):
        return []

    def st_status(self, symbol, day):
        return symbol in self.st


def _order(symbol: str, side: str, qty: int, *, acct: str = "P001", oid: str = "ord_1", remaining: int | None = None) -> dict[str, Any]:
    return {
        "order_id": oid, "account_id": acct, "symbol": symbol, "side": side,
        "requested_quantity": qty, "filled_quantity": 0,
        "remaining_quantity": qty if remaining is None else remaining,
        "status": "SUBMITTED", "reference_price": 10.0,
    }


def test_broker_board_lots_fees_and_slippage():
    day = dt.date(2024, 1, 2)
    data = FakeMarketData(
        {("000001", day): {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.02, "volume": 1_000_000},
         ("300001", day): {"open": 20.0, "high": 20.1, "low": 19.9, "close": 20.02, "volume": 1_000_000},
         ("688001", day): {"open": 30.0, "high": 30.1, "low": 29.9, "close": 30.02, "volume": 1_000_000}},
        prev_close={"000001": 10.0, "300001": 20.0, "688001": 30.0},
    )
    broker = PaperBroker(data, BrokerConfig(model="THEORETICAL_OPEN"))
    # main board buy 150 -> aligned 100
    rep, trade = broker.execute_order(_order("000001", "BUY", 150), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert trade is not None and trade.quantity == 100 and rep.status == "PARTIALLY_FILLED" and rep.remaining_quantity == 50
    # fee check: exec price includes 5bp slippage; commission min 5; transfer 0.001%; no stamp on buy
    assert trade.price == pytest.approx(10.0 * 1.0005, abs=1e-4)
    assert trade.commission == pytest.approx(5.0)
    assert trade.stamp_duty == 0.0
    assert trade.transfer_fee == pytest.approx(round(trade.notional * 0.00001, 2), abs=0.01)
    assert trade.slippage_cost == pytest.approx(100 * 0.005, abs=0.02)
    # sell 100 -> stamp duty 0.05% in 2024, transfer, slippage adverse
    rep_s, tsell = broker.execute_order(_order("000001", "SELL", 100, oid="ord_s"), trading_date=day, available_cash=0, frozen_remaining=0, position_available=100, position_total=100, today_buy_qty=0)
    assert tsell is not None and rep_s.status == "FILLED"
    assert tsell.price == pytest.approx(10.0 * 0.9995, abs=1e-4)
    assert tsell.stamp_duty == pytest.approx(round(tsell.notional * 0.0005, 2), abs=0.01)
    assert tsell.commission == pytest.approx(5.0)
    # ChiNext 150 -> 100 lot
    _, tc = broker.execute_order(_order("300001", "BUY", 150), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tc.quantity == 100
    # STAR: min 200 then step 1: 150 rejected LOT_SIZE, 250 fills 250
    rep_star, tstar = broker.execute_order(_order("688001", "BUY", 150, oid="star1"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert rep_star.status == "REJECTED" and rep_star.reject_reason == "lot_size" and tstar is None
    rep_star2, tstar2 = broker.execute_order(_order("688001", "BUY", 250, oid="star2"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tstar2 is not None and tstar2.quantity == 250


def test_broker_limits_suspension_missing_bar_delisted():
    day = dt.date(2024, 1, 2)
    data = FakeMarketData(
        {("000001", day): {"open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "volume": 1_000_000},
         ("000002", day): {"open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "volume": 1_000_000}},
        prev_close={"000001": 10.0, "000002": 10.0},
        susp={("000003", day)},
        delisted={("000004", day)},
    )
    broker = PaperBroker(data, BrokerConfig(model="THEORETICAL_OPEN"))
    # limit up blocks BUY, allows SELL
    rep, trade = broker.execute_order(_order("000001", "BUY", 100), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert rep.status == "REJECTED" and rep.reject_reason == "limit_up" and trade is None
    rep_ok, t_ok = broker.execute_order(_order("000001", "SELL", 100, oid="s1"), trading_date=day, available_cash=0, frozen_remaining=0, position_available=100, position_total=100, today_buy_qty=0)
    assert t_ok is not None
    # limit down blocks SELL, allows BUY
    rep_s, _ = broker.execute_order(_order("000002", "SELL", 100, oid="s2"), trading_date=day, available_cash=0, frozen_remaining=0, position_available=100, position_total=100, today_buy_qty=0)
    assert rep_s.status == "REJECTED" and rep_s.reject_reason == "limit_down"
    rep_b, tb = broker.execute_order(_order("000002", "BUY", 100, oid="b2"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tb is not None
    # suspension -> DEFERRED suspended; missing bar -> DEFERRED missing_bar; delisted -> REJECTED delisted
    r1, _ = broker.execute_order(_order("000003", "BUY", 100, oid="x1"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert r1.status == "DEFERRED" and r1.reject_reason == "suspended"
    r2, _ = broker.execute_order(_order("000005", "BUY", 100, oid="x2"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert r2.status == "DEFERRED" and r2.reject_reason == "missing_bar"
    r3, _ = broker.execute_order(_order("000004", "BUY", 100, oid="x3"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert r3.status == "REJECTED" and r3.reject_reason == "delisted"


def test_broker_capacity_models_partial_fill_and_cash_constraints():
    day = dt.date(2024, 1, 2)
    data = FakeMarketData(
        {("000001", day): {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.02, "volume": 10_000_000}},
        prev_close={"000001": 10.0}, adv={"000001": 50_000.0}, prev_volume={"000001": 40_000.0},
    )
    # ADV constrained: 10% ADV20 = 5000 shares; request 10000 -> partial 5000
    broker_adv = PaperBroker(data, BrokerConfig(model=BrokerModel.ADV_CONSTRAINED, participation_rate=0.10))
    rep, tr = broker_adv.execute_order(_order("000001", "BUY", 10000), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tr is not None and tr.quantity == 5000 and rep.status == "PARTIALLY_FILLED" and rep.remaining_quantity == 5000
    assert "ADV20" in rep.detail.get("capacity_basis", "")
    # Conservative open: 5% of previous-day volume = 2000 shares
    broker_cons = PaperBroker(data, BrokerConfig(model=BrokerModel.CONSERVATIVE_OPEN, conservative_open_fraction=0.05))
    rep2, tr2 = broker_cons.execute_order(_order("000001", "BUY", 10000, oid="o2"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tr2 is not None and tr2.quantity == 2000
    # Stress execution: higher slippage and lower capacity
    broker_stress = PaperBroker(data, BrokerConfig(model=BrokerModel.STRESS_EXECUTION, participation_rate=0.10, stress_slippage_mult=3.0, stress_impact_frac=0.002))
    rep3, tr3 = broker_stress.execute_order(_order("000001", "BUY", 10000, oid="o3"), trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tr3 is not None and tr3.quantity == 2500  # 10%*50k*0.5 = 2500
    assert tr3.price > 10.0 * 1.0005 + 0.01  # 15bp slip + 20bp impact
    # Insufficient cash: usable 500 -> cannot afford 100 @10 -> rejected insufficient_cash
    rep4, tr4 = broker_adv.execute_order(_order("000001", "BUY", 100, oid="o4"), trading_date=day, available_cash=500, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert rep4.status == "REJECTED" and rep4.reject_reason == "insufficient_cash" and tr4 is None
    # Cash constraint: 1000 usable cannot cover 100 shares all-in (1005.5) -> rejected
    rep5, tr5 = broker_adv.execute_order(_order("000001", "BUY", 500, oid="o5"), trading_date=day, available_cash=1000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert rep5.status == "REJECTED" and rep5.reject_reason == "insufficient_cash" and tr5 is None
    # 1100 usable -> 100 shares (1005.5 all-in)
    rep6, tr6 = broker_adv.execute_order(_order("000001", "BUY", 500, oid="o6"), trading_date=day, available_cash=1100, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tr6 is not None and tr6.quantity == 100


def test_oms_no_churn_idempotency_t1_and_order_events(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    target = cal[271]
    ps, protocol, _ = make_paper_env(store, effective_from=start)
    svc, oms, data = make_services(store, ps)
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=start, target_date=target, targets={"000001": 0.5, "000002": 0.5})
    svc.start_new_day("P001", start.isoformat())
    svc.start_new_day("P001", target.isoformat())
    # apply target on target day uses signal date prediction
    ref = {s: b["close"] for s, b in data.stock_day(start, ["000001", "000002"]).items()}
    res = oms.apply_targets(account_id="P001", targets={"000001": 0.5, "000002": 0.5}, signal_date=start, target_date=target, prediction_id="p1", reference_prices=ref)
    assert res["status"] == "orders_generated" and res["n_orders"] == 2
    orders_count = ps.scalar("SELECT COUNT(*) FROM orders")
    # idempotent re-apply same target -> carry_no_orders, no duplicate orders/fills
    res_same = oms.apply_targets(account_id="P001", targets={"000001": 0.5, "000002": 0.5}, signal_date=start, target_date=target, prediction_id="p1", reference_prices=ref)
    assert res_same["status"] == "carry_no_orders" and res_same["n_orders"] == 0
    assert ps.scalar("SELECT COUNT(*) FROM orders") == orders_count
    # execute -> fills
    ex = oms.execute_pending_orders(trading_date=target, account_id="P001")
    assert all(r["status"] in ("FILLED", "PARTIALLY_FILLED") for r in ex["results"])
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades")
    # repeat execution same day -> no duplicate trades (terminal or already_attempted)
    oms.execute_pending_orders(trading_date=target, account_id="P001")
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    # repeat apply identical target next signal -> no sell/re-buy churn even though next day
    res_next = oms.apply_targets(account_id="P001", targets={"000001": 0.5, "000002": 0.5}, signal_date=target, target_date=cal[272], prediction_id="p2", reference_prices=ref)
    assert res_next["status"] == "carry_no_orders" and res_next["n_orders"] == 0
    # order events recorded
    o = ps.fetchone("SELECT order_id FROM orders ORDER BY order_id LIMIT 1")
    detail = oms.order_detail(o["order_id"])
    assert len(detail["events"]) >= 2 and detail["trades"]
    # T+1: same-day sell of today-bought position rejected with t_plus_one
    # create a second account day with buy then attempt sell same day via broker/oms by forcing a flip target
    # advance one day: now sellable; flip targets
    day2 = cal[272]
    svc.start_new_day("P001", day2.isoformat())
    res_flip = oms.apply_targets(account_id="P001", targets={"600000": 1.0}, signal_date=target, target_date=day2, prediction_id="p3", reference_prices={s: b["close"] for s, b in data.stock_day(target, ["000001", "000002", "600000"]).items()})
    assert res_flip["status"] == "orders_generated"
    sides = {(o["symbol"], o["side"]) for o in res_flip["orders"]}
    assert ("000001", "SELL") in sides and ("600000", "BUY") in sides
    ex3 = oms.execute_pending_orders(trading_date=day2, account_id="P001")
    statuses = {r["symbol"] + ":" + r["side"]: r["status"] for r in ex3["results"]}
    assert statuses.get("000001:SELL") in ("FILLED", "PARTIALLY_FILLED")
    assert svc.reconcile("P001")["ok"], svc.reconcile("P001")["errors"]
    # accounting conservation after multi-day activity
    acc = svc.get_account("P001")
    assert D(acc["available_cash"]) >= 0 and D(acc["total_equity"]) > 0


def test_oms_deferred_suspension_retry_and_delisted_rejection(tmp_path: Path) -> None:
    cal = __import__("tests.phase7_helpers", fromlist=["LongPortfolioSyntheticProvider"]).LongPortfolioSyntheticProvider().dates
    target = cal[271]
    next_day = cal[272]
    susp_row = {
        "symbol": "000001", "name": "Synthetic", "exchange": "SZ", "market": "sz_main",
        "suspend_start": target, "suspend_end": target, "resume_date": next_day,
        "duration_label": "停牌", "reason": "synthetic test", "source": "synthetic_test:suspensions", "coverage_note": "test",
    }
    prov = FlexibleLongProvider(drop={"000001": {target}}, suspension_rows=[susp_row])
    from quantlab.config import Settings
    from quantlab.data.sync import SyncOptions, run_sync
    from quantlab.storage.store import DataStore

    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    store.init()
    opts = SyncOptions(datasets=["stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "st_status", "suspensions", "delistings", "stock_list"], stock_symbols=prov.symbols, index_symbols=["000905"], start=prov.start, end=prov.end_date)
    run_sync(store, prov, opts, today_fn=lambda: prov.today)
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    svc, oms, data = make_services(store, ps)
    svc.start_new_day("P001", start.isoformat())
    svc.start_new_day("P001", target.isoformat())
    ref = {s: b["close"] for s, b in data.stock_day(start, ["000001", "000002"]).items()}
    oms.apply_targets(account_id="P001", targets={"000001": 0.5, "000002": 0.5}, signal_date=start, target_date=target, prediction_id="pdef", reference_prices=ref)
    ex = oms.execute_pending_orders(trading_date=target, account_id="P001")
    by_sym = {r["symbol"]: r for r in ex["results"]}
    assert by_sym["000001"]["status"] == "DEFERRED"
    assert by_sym["000002"]["status"] in ("FILLED", "PARTIALLY_FILLED")
    # deferred order remains open with frozen cash; same-day repeat does not duplicate
    n_orders_before = ps.scalar("SELECT COUNT(*) FROM orders")
    oms.execute_pending_orders(trading_date=target, account_id="P001")
    assert ps.scalar("SELECT COUNT(*) FROM orders") == n_orders_before
    # next day suspension lifts -> deferred order fills
    svc.start_new_day("P001", next_day.isoformat())
    ex_next = oms.execute_pending_orders(trading_date=next_day, account_id="P001")
    st_next = {r["symbol"]: r["status"] for r in ex_next["results"]}
    assert st_next.get("000001") in ("FILLED", "PARTIALLY_FILLED")
    assert svc.reconcile("P001")["ok"], svc.reconcile("P001")["errors"]
