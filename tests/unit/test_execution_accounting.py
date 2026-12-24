"""Execution layer (costs, slippage, limits, broker) and accounting tests (synthetic)."""

from __future__ import annotations

import datetime as dt

import pytest

from quantlab.accounting import (
    Account,
    Position,
    bonus_shares_after,
    check_account_identity,
    cost_basis_after_buy,
    dividend_amounts,
    effective_delisted_haircut,
    realized_pnl_on_sell,
    valuation_mark,
)
from quantlab.execution import (
    Broker,
    CostModel,
    OrderStatus,
    RejectionReason,
    board_of,
    ex_rights_reference_price,
    historical_stamp_duty_rates,
    historical_transfer_fee_rate,
    price_limit_pct,
    theoretical_limit_prices,
    theoretical_limit_reason,
)


def test_historical_stamp_duty_and_transfer_fee_schedules() -> None:
    assert historical_stamp_duty_rates(dt.date(2016, 1, 4))[0] == 0.001
    assert historical_stamp_duty_rates(dt.date(2023, 8, 27))[0] == 0.001
    assert historical_stamp_duty_rates(dt.date(2023, 8, 28))[0] == 0.0005
    assert historical_transfer_fee_rate(dt.date(2016, 1, 4)) == 0.00002
    assert historical_transfer_fee_rate(dt.date(2022, 4, 28)) == 0.00002
    assert historical_transfer_fee_rate(dt.date(2022, 4, 29)) == 0.00001

    cm = CostModel(
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="historical",
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
    )
    # sell stamp duty follows trade date schedule
    assert cm.stamp_duty(dt.date(2016, 1, 4), "SELL", 100_000.0) == 100.0
    assert cm.stamp_duty(dt.date(2023, 8, 28), "SELL", 100_000.0) == 50.0
    assert cm.stamp_duty(dt.date(2023, 8, 28), "BUY", 100_000.0) == 0.0
    assert cm.transfer_fee(dt.date(2016, 1, 4), 100_000.0) == 2.0
    assert cm.transfer_fee(dt.date(2023, 1, 4), 100_000.0) == 1.0
    # commission min and rounding
    assert cm.commission(1000.0) == 5.0
    assert cm.commission(100_000.0) == 30.0
    assert cm.commission(0.0) == 0.0


def test_cost_modes_multiplier_and_slippage() -> None:
    cm = CostModel(
        commission_rate=0.001,
        min_commission=5.0,
        stamp_duty_mode="fixed",
        stamp_duty_rate=0.0005,
        transfer_fee_mode="off",
        slippage_mode="fixed",
        slippage_fixed=0.01,
        cost_multiplier=1.0,
    )
    assert cm.execution_price(10.0, "BUY") == pytest.approx(10.01)
    assert cm.execution_price(10.0, "SELL") == pytest.approx(9.99)
    b = Broker(cost_model=cm, lot_size=100)
    fees = b.fees(date=dt.date(2024, 1, 2), side="SELL", open_price=10.0, shares=1000)
    assert fees["exec_price"] == pytest.approx(9.99)
    assert fees["notional"] == pytest.approx(9990.0)
    assert fees["commission"] == pytest.approx(9.99)
    assert fees["stamp_duty"] == pytest.approx(5.0)
    assert fees["transfer_fee"] == 0.0
    assert fees["slippage_cost"] == pytest.approx(10.0)

    zero = CostModel(
        commission_rate=0.001,
        min_commission=5.0,
        stamp_duty_mode="fixed",
        stamp_duty_rate=0.0005,
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
        cost_multiplier=0.0,
    )
    assert zero.commission(100000.0) == 0.0
    assert zero.stamp_duty(dt.date(2024, 1, 2), "SELL", 100000.0) == 0.0
    assert zero.transfer_fee(dt.date(2024, 1, 2), 100000.0) == 0.0
    assert zero.execution_price(10.0, "BUY") == 10.0

    double = CostModel(
        commission_rate=0.001,
        min_commission=5.0,
        stamp_duty_mode="fixed",
        stamp_duty_rate=0.0005,
        transfer_fee_mode="fixed",
        transfer_fee_rate=0.00001,
        slippage_mode="bps",
        slippage_bps=5.0,
        cost_multiplier=2.0,
    )
    assert double.commission(100000.0) == 200.0
    assert double.stamp_duty(dt.date(2024, 1,2), "SELL", 100000.0) == 100.0
    assert double.transfer_fee(dt.date(2024, 1,2), 100000.0) == 2.0
    assert double.execution_price(10.0, "BUY") == pytest.approx(10.01)

    off = CostModel(slippage_mode="off")
    assert off.execution_price(10.0, "SELL") == 10.0
    assert CostModel(stamp_duty_mode="off").stamp_duty(dt.date(2024, 1, 2), "SELL", 1e5) == 0.0


def test_broker_lot_sizing_and_order_enums() -> None:
    cm = CostModel(
        commission_rate=0.001,
        min_commission=5.0,
        stamp_duty_mode="off",
        transfer_fee_mode="off",
        slippage_mode="off",
    )
    b = Broker(cost_model=cm, lot_size=100)
    # 100 shares at 10 = 1000 + 5 commission = 1005; budget 1004 -> 0 lots, 1005 -> 1 lot
    assert b.max_affordable_lots(1004.0, 10.0) == 0
    assert b.max_affordable_lots(1005.0, 10.0) == 1
    assert {s.value for s in OrderStatus} >= {"CREATED", "FILLED", "REJECTED", "PARTIALLY_FILLED"}
    assert RejectionReason.LIMIT_UP.value == "limit_up"
    assert RejectionReason.T_PLUS_ONE.value == "t_plus_one"


def test_boards_and_price_limit_rules_and_theoretical_limits() -> None:
    assert board_of("600000") == "main"
    assert board_of("300001") == "chinext"
    assert board_of("688001") == "star"
    assert board_of("920001") == "bse"
    assert price_limit_pct(dt.date(2016, 1, 4), "main", is_st=False) == 0.10
    assert price_limit_pct(dt.date(2016, 1, 4), "main", is_st=True) == 0.05
    assert price_limit_pct(dt.date(2019, 1, 4), "chinext") == 0.10
    assert price_limit_pct(dt.date(2020, 8, 24), "chinext") == 0.20
    assert price_limit_pct(dt.date(2019, 8, 1), "star") == 0.20
    assert price_limit_pct(dt.date(2022, 1, 4), "bse") == 0.30
    down, up = theoretical_limit_prices(10.0, 0.10)
    assert (down, up) == (9.0, 11.0)
    assert ex_rights_reference_price(10.0, cash_dividend_per_share=1.0, transfer_shares_per_share=1.0) == pytest.approx(4.5)
    # buy at theoretical limit-up is blocked; sell at limit-down blocked; sell at limit-up allowed
    assert (
        theoretical_limit_reason(
            date=dt.date(2024, 1, 4), symbol="600000", board="main", is_st_known_true=False,
            listing_days=100, reference_price=10.0, open_price=11.0, side="BUY",
        )
        == "limit_up"
    )
    assert (
        theoretical_limit_reason(
            date=dt.date(2024, 1, 4), symbol="600000", board="main", is_st_known_true=False,
            listing_days=100, reference_price=10.0, open_price=9.0, side="SELL",
        )
        == "limit_down"
    )
    assert (
        theoretical_limit_reason(
            date=dt.date(2024, 1, 4), symbol="600000", board="main", is_st_known_true=False,
            listing_days=100, reference_price=10.0, open_price=11.0, side="SELL",
        )
        is None
    )
    # new listings (<10 trading days) exempt from the theoretical model
    assert (
        theoretical_limit_reason(
            date=dt.date(2024, 1, 4), symbol="600000", board="main", is_st_known_true=False,
            listing_days=3, reference_price=10.0, open_price=11.0, side="BUY",
        )
        is None
    )
    # ST main board uses 5% band
    assert (
        theoretical_limit_reason(
            date=dt.date(2024, 1, 4), symbol="000001", board="main", is_st_known_true=True,
            listing_days=100, reference_price=10.0, open_price=10.5, side="BUY",
        )
        == "limit_up"
    )


def test_accounting_corporate_actions_cost_basis_and_identity() -> None:
    gross, tax, net = dividend_amounts(1000, 0.5, 0.1)
    assert (gross, tax, net) == pytest.approx((500.0, 50.0, 450.0))
    assert dividend_amounts(0, 0.5, 0.0) == (0.0, 0.0, 0.0)
    assert bonus_shares_after(1000, 0.2, 0.3, integer=True) == 1500
    assert bonus_shares_after(1050, 0.2, 0.0, integer=True) == 1260
    assert bonus_shares_after(100, 0.25, 0.0, integer=True) == 125
    assert bonus_shares_after(100.0, 0.25, 0.0, integer=False) == pytest.approx(125.0)

    basis = cost_basis_after_buy(0.0, 10000.0, 5.0, 1.0)
    assert basis == 10006.0
    remaining, sold_basis, realized = realized_pnl_on_sell(basis, 1000, 400, 4800.0)
    assert sold_basis == pytest.approx(10006.0 * 0.4)
    assert remaining == pytest.approx(basis - sold_basis)
    assert realized == pytest.approx(4800.0 - sold_basis)
    rem2, sold2, r2 = realized_pnl_on_sell(basis, 1000, 1000, 12000.0)
    assert rem2 == 0.0 and sold2 == pytest.approx(basis) and r2 == pytest.approx(12000.0 - basis)

    assert effective_delisted_haircut("frozen_last_close", 0.5) == 0.0
    assert effective_delisted_haircut("haircut", 0.5) == 0.5
    assert effective_delisted_haircut("zero_write_off", 0.0) == 1.0
    assert valuation_mark(10.0, delisted_frozen=True, haircut=0.5) == 5.0
    assert valuation_mark(10.0, delisted_frozen=False, haircut=0.5) == 10.0

    acct = Account(cash=1000.0)
    p = acct.position("000001")
    p.shares = 100
    p.cost_basis = 900.0
    p.close = 10.0
    assert p.market_value == 1000.0
    assert p.unrealized_pnl == 100.0
    assert acct.total_assets() == 2000.0
    acct.dividends_receivable = 50.0
    assert acct.total_assets() == 2050.0
    check_account_identity(
        cash=acct.cash, position_value=acct.position_value(),
        dividends_receivable=acct.dividends_receivable, total_assets=acct.total_assets(),
    )
    with pytest.raises(ValueError):
        check_account_identity(cash=-1.0, position_value=0.0, dividends_receivable=0.0, total_assets=-1.0)
    with pytest.raises(ValueError):
        check_account_identity(cash=100.0, position_value=0.0, dividends_receivable=0.0, total_assets=101.0)
    pos = Position(symbol="X", shares=100, cost_basis=1000.0, close=12.0)
    assert pos.avg_cost == 10.0 and pos.unrealized_pnl == 200.0
