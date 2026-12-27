"""Phase 3.2 execution-realism, risk-control and selection tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.engine import run_portfolio_backtest
from tests.helpers import n_business_days

DATES = n_business_days(dt.date(2024, 1, 2), 120)


def _bars(
    symbols: list[str],
    dates: list[dt.date],
    closes: dict[str, list[float]],
    *,
    opens: dict[str, list[float]] | None = None,
    volumes: dict[str, list[float]] | None = None,
    amounts: dict[str, list[float]] | None = None,
    skip: dict[str, set[int]] | None = None,
) -> pl.DataFrame:
    rows = []
    skip = skip or {}
    for sym in symbols:
        for i, d in enumerate(dates):
            if i in skip.get(sym, set()):
                continue
            cl = float(closes[sym][i])
            op = float(opens[sym][i]) if opens is not None else cl
            vol = float(volumes[sym][i]) if volumes is not None else 1_000_000.0
            amt = float(amounts[sym][i]) if amounts is not None else op * vol
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "open": op,
                    "high": max(op, cl) + 0.01,
                    "low": min(op, cl) - 0.01,
                    "close": cl,
                    "volume": vol,
                    "amount": amt,
                    "turnover_rate_pct": 1.0,
                }
            )
    return pl.DataFrame(rows)


def _universe(symbols: list[str]) -> tuple[pl.DataFrame, pl.DataFrame]:
    stock_list = pl.DataFrame(
        [
            {
                "symbol": s,
                "name": s,
                "exchange": "SH" if s.startswith("6") else "SZ",
                "board": "main",
                "list_date": dt.date(2010, 1, 4),
            }
            for s in symbols
        ]
    )
    delistings = pl.DataFrame(
        schema={
            "symbol": pl.String, "name": pl.String, "exchange": pl.String, "board": pl.String,
            "list_date": pl.Date, "delist_date": pl.Date,
        }
    )
    return stock_list, delistings


def _cfg(start_idx: int = 30, **overrides: object) -> PortfolioConfig:
    base: dict[str, object] = {
        "start_date": DATES[start_idx],
        "end_date": DATES[-1],
        "strategy": "custom_weights",
        "weighting": "custom",
        "custom_weights": (("000001", 1.0),),
        "rebalance": "every_n",
        "rebalance_every_n": 60,
        "top_n": 1,
        "initial_capital": 1_000_000.0,
        "max_weight": 1.0,
        "cash_buffer": 0.0,
        "commission_rate": 0.0,
        "min_commission": 0.0,
        "stamp_duty_mode": "off",
        "transfer_fee_mode": "off",
        "slippage_mode": "off",
        "benchmark_index": "",
        "enforce_limit_status": False,
        "limit_price_model": "off",
        "exclude_st": False,
        "exclude_suspended": True,
        "exclude_zero_volume": True,
        "universe_mode": "research",
        "st_covered_exchanges": (),
        "warmup_calendar_days": 120,
        "delisted_policy": "frozen_last_close",
    }
    base.update(overrides)
    if base.get("strategy") != "custom_weights":
        if "weighting" not in overrides:
            base["weighting"] = "equal"
        if "custom_weights" not in overrides:
            base["custom_weights"] = ()
    return PortfolioConfig(**base)


def _run(
    bars: pl.DataFrame,
    symbols: list[str],
    cfg: PortfolioConfig,
    *,
    trading_status_history: pl.DataFrame | None = None,
    factor_reference: dict | None = None,
):
    stock_list, delistings = _universe(symbols)
    return run_portfolio_backtest(
        bars,
        DATES,
        cfg,
        stock_list=stock_list,
        delistings=delistings,
        all_trade_dates=DATES,
        trading_status_history=trading_status_history,
        factor_reference=factor_reference,
    )


# --------------------------------------------------------------- delay tests
def test_delay_execution_uses_later_open_and_lag() -> None:
    n = 120
    closes = [10.0 + 0.01 * i for i in range(n)]
    opens = [10.0 + 0.01 * i + 0.5 for i in range(n)]  # open != close
    bars = _bars(["000001"], DATES, {"000001": closes}, opens={"000001": opens})
    start_idx = 30
    for sched, delay in (("same_day", 0), ("delay_1", 1), ("delay_2", 2)):
        res = _run(bars, ["000001"], _cfg(start_idx=start_idx, execution_schedule=sched))
        trades = res.trades.to_dicts()
        assert len(trades) >= 1
        # first plan row is start_idx (every_n anchored at window start)
        first_exec_row = start_idx + delay
        assert trades[0]["date"] == DATES[first_exec_row]
        assert trades[0]["open_price"] == pytest.approx(opens[first_exec_row])
        assert trades[0]["exec_price"] == pytest.approx(opens[first_exec_row])
        em = res.info["execution_model"]
        assert em["execution_schedule"] == sched
        if delay:
            assert em["avg_execution_lag_trading_days"] == pytest.approx(1 + delay)

    # delay_1 fills at day t+1 open, not day t open (different price)
    r_same = _run(bars, ["000001"], _cfg(start_idx=start_idx, execution_schedule="same_day"))
    r_d1 = _run(bars, ["000001"], _cfg(start_idx=start_idx, execution_schedule="delay_1"))
    assert r_same.trades.to_dicts()[0]["open_price"] != r_d1.trades.to_dicts()[0]["open_price"]
    # signal date unchanged; only execution date shifts
    assert r_same.trades.to_dicts()[0]["signal_date"] == r_d1.trades.to_dicts()[0]["signal_date"]


# --------------------------------------------------------------- split tests
def test_split_2_3_5_executes_across_tranches_and_cash_stays_nonnegative() -> None:
    n = 120
    closes = [10.0 + 0.005 * i for i in range(n)]
    opens = [10.0 + 0.005 * i + 0.2 for i in range(n)]
    bars = _bars(["000001"], DATES, {"000001": closes}, opens={"000001": opens})
    start_idx = 30
    same = _run(bars, ["000001"], _cfg(start_idx=start_idx, execution_schedule="same_day"))
    same_shares = int(same.trades.to_dicts()[0]["shares"])
    for sched, n_days in (("split_2", 2), ("split_3", 3), ("split_5", 5)):
        res = _run(bars, ["000001"], _cfg(start_idx=start_idx, execution_schedule=sched))
        trades = res.trades.to_dicts()
        dates = sorted({t["date"] for t in trades})
        assert len(dates) == n_days, (sched, dates)
        assert dates[0] == DATES[start_idx]
        assert dates[-1] == DATES[start_idx + n_days - 1]
        total_bought = sum(int(t["shares"]) for t in trades if t["side"] == "BUY")
        # lot rounding across tranches may differ from single-shot by at most a few lots
        assert abs(total_bought - same_shares) <= 100 * n_days
        final_pos = res.positions.to_dicts()[-1]
        assert final_pos["shares"] >= 0
        assert res.metrics["final_nav"] > 0
        em = res.info["execution_model"]
        assert em["execution_schedule"] == sched
        assert em["split_expired_residual_orders"] >= 0
        # daily cash never negative
        assert min(res.daily["cash"].to_list()) >= -1e-6


def test_split_rolls_unfilled_tranche_and_records_expiry() -> None:
    n = 120
    closes = [10.0] * n
    # symbol suspended (missing bar) on day start_idx and start_idx+1 for split_3
    bars = _bars(
        ["000001"], DATES, {"000001": closes}, skip={"000001": {30, 31}}
    )
    res = _run(bars, ["000001"], _cfg(start_idx=30, execution_schedule="split_3"))
    trades = res.trades.to_dicts()
    # day 30/31 are missing -> cannot trade; day 32 first tranche catches up part,
    # and the remaining target expires because tranches 2 and 3 are exhausted.
    assert all(t["date"] >= DATES[32] for t in trades)
    assert sum(int(t["shares"]) for t in trades) > 0
    em = res.info["execution_model"]
    assert em["split_expired_residual_orders"] >= 0
    assert em["orders_rejected"] >= 0


def test_split_new_signal_supersedes_unfinished_tranches() -> None:
    n = 120
    closes = [10.0 + 0.01 * i for i in range(n)]
    bars = _bars(["000001"], DATES, {"000001": closes})
    cfg = _cfg(
        start_idx=30,
        strategy="custom_weights",
        weighting="custom",
        custom_weights=(("000001", 1.0),),
        rebalance="weekly",
        rebalance_every_n=5,
        execution_schedule="split_5",
    )
    res = _run(bars, ["000001"], cfg)
    em = res.info["execution_model"]
    assert em["split_superseded_rebalances"] > 0


# ------------------------------------------------------- liquidity cap tests
def test_adv20_amount_cap_limits_fills_and_uses_prior_days() -> None:
    n = 120
    closes = [10.0] * n
    # constant prior amount 1e8 CNY -> cap at 0.1% = 100,000 CNY/day -> 10,000 shares @10
    amounts = [1e8] * n
    bars = _bars(["000001"], DATES, {"000001": closes}, amounts={"000001": amounts})
    cfg = _cfg(
        start_idx=30,
        fill_model="adv20_amount_cap",
        max_participation=0.001,
        rebalance="every_n",
        rebalance_every_n=60,
    )
    res = _run(bars, ["000001"], cfg)
    trades = res.trades.to_dicts()
    first_day = [t for t in trades if t["date"] == DATES[30]]
    assert first_day
    filled = sum(int(t["shares"]) for t in first_day if t["side"] == "BUY")
    assert filled <= 10_000 + 100  # board lots; cap based on prior 20-day ADV
    em = res.info["execution_model"]
    assert em["adv_cap_reduced_orders"] >= 1
    assert em["avg_order_adv_ratio"] is not None
    # A second rebalance later is also capped; orders do not use same-day amount
    assert res.metrics["final_nav"] > 0

    # tiny participation -> all buys rejected by liquidity
    cfg_tiny = _cfg(
        start_idx=30, fill_model="adv20_amount_cap", max_participation=1e-9, rebalance="every_n",
        rebalance_every_n=60,
    )
    res_tiny = _run(bars, ["000001"], cfg_tiny)
    em_tiny = res_tiny.info["execution_model"]
    assert em_tiny["adv_cap_rejected_orders"] >= 1
    assert res_tiny.trades.height == 0


def test_adv20_cap_no_lookahead_future_amount_perturbation() -> None:
    n = 120
    closes = [10.0] * n
    base_amounts = [1e8] * n
    pert_amounts = list(base_amounts)
    for i in range(31, n):  # perturb amounts after the first execution day
        pert_amounts[i] = 1e12
    b1 = _bars(["000001"], DATES, {"000001": closes}, amounts={"000001": base_amounts})
    b2 = _bars(["000001"], DATES, {"000001": closes}, amounts={"000001": pert_amounts})
    cfg = _cfg(start_idx=30, fill_model="adv20_amount_cap", max_participation=0.001)
    r1 = _run(b1, ["000001"], cfg)
    r2 = _run(b2, ["000001"], cfg)
    t1 = [t for t in r1.trades.to_dicts() if t["date"] == DATES[30]]
    t2 = [t for t in r2.trades.to_dicts() if t["date"] == DATES[30]]
    assert t1 and t2
    assert t1[0]["shares"] == t2[0]["shares"]


# ----------------------------------------------------------- impact tests
def test_sqrt_impact_model_price_formula_and_cost_reporting() -> None:
    n = 120
    # oscillating returns to give non-zero sigma
    closes = [10.0]
    for i in range(1, n):
        closes.append(closes[-1] * (1.0 + (0.02 if i % 2 else -0.015)))
    amounts = [5e8] * n
    bars = _bars(["000001"], DATES, {"000001": closes}, amounts={"000001": amounts})
    y = 0.5
    cfg = _cfg(
        start_idx=30, impact_model="sqrt", impact_y=y, impact_sigma_window=20,
        rebalance="every_n", rebalance_every_n=60,
    )
    res = _run(bars, ["000001"], cfg)
    trade = res.trades.to_dicts()[0]
    row = 30
    # prior 20 returns: rows row-20..row-1 (return r = close[r]/close[r-1]-1)
    rets = np.array([closes[i] / closes[i - 1] - 1.0 for i in range(row - 20, row)])
    sigma = float(np.std(rets, ddof=1))
    adv = float(np.mean(amounts[row - 20 : row]))
    order_value = trade["shares"] * trade["open_price"]
    expected_impact = y * sigma * math.sqrt(order_value / adv)
    expected_price = trade["open_price"] * (1.0 + expected_impact)
    assert trade["exec_price"] == pytest.approx(expected_price, rel=1e-6)
    em = res.info["execution_model"]
    assert em["impact_model"] == "sqrt"
    assert em["impact_y"] == y
    assert em["impact_cost_total"] == pytest.approx(
        trade["shares"] * (trade["exec_price"] - trade["open_price"]), rel=1e-6
    )
    # impact increases execution price vs no-impact run
    res_none = _run(
        bars, ["000001"], _cfg(start_idx=30, impact_model="none", rebalance="every_n", rebalance_every_n=60)
    )
    assert trade["exec_price"] > res_none.trades.to_dicts()[0]["exec_price"]


# ---------------------------------------------------- conservative-open tests
def test_conservative_open_blocks_limit_up_and_caps_by_prior_volume() -> None:
    n = 120
    closes = [10.0] * n
    opens = [10.0] * n
    opens[30] = 11.0  # +10% vs prev close 10.0 -> theoretical limit-up open
    bars = _bars(
        ["000001"], DATES, {"000001": closes},
        opens={"000001": opens}, volumes={"000001": [1_000.0] * n},
    )
    cfg = _cfg(
        start_idx=30, conservative_open=True, fill_model="open_full",
        max_participation=0.10, enforce_limit_status=True, limit_price_model="off",
    )
    res = _run(bars, ["000001"], cfg)
    first_day = [t for t in res.trades.to_dicts() if t["date"] == DATES[30]]
    assert first_day == []  # limit-up open not fillable
    # planned order was rejected as limit_up
    assert any(o["status"] == "REJECTED" for o in res.orders.to_dicts())

    # Not at limit: capped by prior-day volume * participation (100 shares)
    opens2 = [10.0] * n
    bars2 = _bars(
        ["000001"], DATES, {"000001": closes},
        opens={"000001": opens2}, volumes={"000001": [1_000.0] * n},
    )
    res2 = _run(bars2, ["000001"], cfg)
    buys = [t for t in res2.trades.to_dicts() if t["side"] == "BUY"]
    assert buys
    assert int(buys[0]["shares"]) <= 100  # 10% * 1,000 shares, aligned to lot
    em = res2.info["execution_model"]
    assert em["conservative_open"] is True
    assert em["conservative_capped_orders"] >= 1
    assert em["opening_auction_volume_available"] is False

    # zero prior-day volume -> no open fill in conservative mode
    bars3 = _bars(
        ["000001"], DATES, {"000001": closes},
        opens={"000001": opens2}, volumes={"000001": [0.0] * n},
    )
    res3 = _run(bars3, ["000001"], cfg)
    assert res3.trades.height == 0


# -------------------------------------------- buffer / min-hold / turnover
def _reversal_bars() -> tuple[pl.DataFrame, list[str]]:
    """3 symbols with rotating 20-day returns so rankings change each rebalance."""
    n = 120
    symbols = ["000001", "000002", "000003"]
    closes: dict[str, list[float]] = {}
    for si, sym in enumerate(symbols):
        p = 10.0
        seq = []
        for i in range(n):
            # different frequencies produce alternating losers/winners
            if (i // 20) % 3 == si:
                p *= 1.03
            elif (i // 20) % 3 == (si + 1) % 3:
                p *= 0.995
            else:
                p *= 1.005
            seq.append(round(p, 4))
        closes[sym] = seq
    return _bars(symbols, DATES, closes), symbols


def test_buffer_exit_rank_retains_held_names_between_top_n_and_buffer() -> None:
    bars, symbols = _reversal_bars()
    base = dict(
        start_idx=20,
        strategy="reversal_20",
        factor="reversal_20",
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=10,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    cfg_no = _cfg(**base)
    cfg_buf = _cfg(buffer_exit_rank=3, **base)
    r_no = _run(bars, symbols, cfg_no)
    r_buf = _run(bars, symbols, cfg_buf)
    assert r_buf.info["execution_model"]["buffer_active_rebalances"] > 0
    # buffer portfolio holds at least as many positions as the strict top-1 strategy
    max_pos_no = max(r_no.daily["n_positions"].to_list())
    max_pos_buf = max(r_buf.daily["n_positions"].to_list())
    assert max_pos_no <= 1
    assert max_pos_buf >= 2


def test_min_hold_days_prevents_early_sells() -> None:
    bars, symbols = _reversal_bars()
    base = dict(
        start_idx=20,
        strategy="reversal_20",
        factor="reversal_20",
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=10,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    r0 = _run(bars, symbols, _cfg(**base))
    r_hold = _run(bars, symbols, _cfg(min_hold_days=45, **base))
    em = r_hold.info["execution_model"]
    assert em["min_hold_protected_sells"] > 0
    sells0 = [t for t in r0.trades.to_dicts() if t["side"] == "SELL"]
    sells_h = [t for t in r_hold.trades.to_dicts() if t["side"] == "SELL"]
    assert len(sells_h) < len(sells0)
    # each SELL in min-hold run must occur at least 45 trading rows after the buy
    buy_rows: dict[str, int] = {}
    date_idx = {d: i for i, d in enumerate(DATES)}
    for t in r_hold.trades.to_dicts():
        if t["side"] == "BUY":
            buy_rows.setdefault(t["symbol"], date_idx[t["date"]])
        else:
            assert date_idx[t["date"]] - buy_rows[t["symbol"]] >= 45


def test_max_turnover_caps_one_way_trade_scale() -> None:
    bars, symbols = _reversal_bars()
    base = dict(
        start_idx=20,
        strategy="reversal_20",
        factor="reversal_20",
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=10,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    r_full = _run(bars, symbols, _cfg(**base))
    r_cap = _run(bars, symbols, _cfg(max_turnover_per_rebalance=0.10, **base))
    # second rebalance (when ranking rotates) should trade far less notional
    d_second = DATES[30]
    tr_full = r_full.daily.filter(pl.col("date") == d_second)["traded_notional"].to_list()[0]
    tr_cap = r_cap.daily.filter(pl.col("date") == d_second)["traded_notional"].to_list()[0]
    assert tr_full > 0
    assert tr_cap < tr_full
    assert tr_cap <= 0.25 * r_cap.daily.filter(pl.col("date") == d_second)["nav"].to_list()[0] + 1.0


# ------------------------------------------------ ST / suspension filter tests
def test_bao_st_source_and_unknown_filter() -> None:
    n = 120
    closes = [10.0] * n
    symbols = ["600001", "000001"]  # SH + SZ
    closes_map = {s: closes for s in symbols}
    bars = _bars(symbols, DATES, closes_map)
    tsh = pl.DataFrame(
        [
            {
                "symbol": "600001", "event_type": "st", "start_date": DATES[0],
                "end_date": DATES[-1], "trading_days": 120, "source": "synthetic_test",
                "retrieved_at": "2024-01-01",
            }
        ]
    )
    base = dict(
        start_idx=25,
        strategy="random_selection",
        random_seed=0,
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=10,
        max_weight=1.0,
        cash_buffer=0.0,
        exclude_st=True,
    )
    # legacy: SH ST unknown -> 600001 allowed
    cfg_legacy = _cfg(**base, st_data_source="legacy", st_covered_exchanges=("SZ",))
    r_leg = _run(bars, symbols, cfg_legacy, trading_status_history=tsh)
    assert 600001 in [int(t["symbol"]) for t in r_leg.trades.to_dicts()]
    # bao: SH covered and ST=true -> 600001 excluded
    cfg_bao = _cfg(**base, st_data_source="bao", st_covered_exchanges=())
    r_bao = _run(bars, symbols, cfg_bao, trading_status_history=tsh)
    assert 600001 not in [int(t["symbol"]) for t in r_bao.trades.to_dicts()]
    # filter_exclude_st_unknown excludes unknown-ST SH under legacy
    cfg_unk = _cfg(
        **base, st_data_source="legacy", st_covered_exchanges=("SZ",),
        filter_exclude_st_unknown=True,
    )
    r_unk = _run(bars, symbols, cfg_unk, trading_status_history=tsh)
    assert 600001 not in [int(t["symbol"]) for t in r_unk.trades.to_dicts()]


def test_long_suspension_risk_filter_excludes_recent_long_gap() -> None:
    n = 120
    closes = [10.0] * n
    symbols = ["000001", "000002"]
    # 000001 has a 15-day missing run ending 10 days before the first signal (row 25)
    skip_idx = set(range(5, 20))
    bars = _bars(
        symbols, DATES, {s: closes for s in symbols}, skip={"000001": skip_idx}
    )
    base = dict(
        start_idx=25,
        strategy="random_selection",
        random_seed=0,
        top_n=2,
        rebalance="every_n",
        rebalance_every_n=10,
        max_weight=0.5,
        cash_buffer=0.0,
    )
    r_base = _run(bars, symbols, _cfg(**base))
    assert 1 in [int(t["symbol"]) for t in r_base.trades.to_dicts()]
    r_filt = _run(
        bars, symbols,
        _cfg(**base, filter_exclude_long_suspension_run=10, filter_exclude_long_suspension_lookback=25),
    )
    first_day_base = [int(t["symbol"]) for t in r_base.trades.to_dicts() if t["date"] == DATES[25]]
    assert 1 in first_day_base
    first_day_filt = [int(t["symbol"]) for t in r_filt.trades.to_dicts() if t["date"] == DATES[25]]
    assert 1 not in first_day_filt
    assert r_filt.info["selection"]["risk_filters"]["excluded_by_reason"].get(
        "exclude_long_suspension", 0
    ) >= 1


def test_market_cap_factor_backtest_selects_smallest_cap_end_to_end() -> None:
    n = 120
    closes = [10.0] * n
    symbols = ["000001", "000002"]
    bars = _bars(symbols, DATES, {s: closes for s in symbols})
    ref = {
        "share_capital": pl.DataFrame(
            [
                {"symbol": "000001", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 1000.0, "float_shares": 500.0, "is_estimated": False},
                {"symbol": "000002", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 100.0, "float_shares": 50.0, "is_estimated": False},
            ]
        ),
        "float_shares_daily": pl.DataFrame(),
        "list_dates": pl.DataFrame(
            [{"symbol": s, "list_date": DATES[0]} for s in symbols]
        ),
        "calendar": DATES,
    }
    cfg = _cfg(
        start_idx=25,
        strategy="single_factor_bottom",
        factor="market_cap",
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=20,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg, factor_reference=ref)
    first_buy = [t for t in res.trades.to_dicts() if t["side"] == "BUY"]
    assert first_buy
    assert first_buy[0]["symbol"] == "000002"  # smaller total market cap


# ------------------------------------------- double sort / matched random
def test_assign_buckets_equal_count_and_tie_break() -> None:
    from quantlab.portfolio.selection import assign_buckets

    vals = np.array([5.0, 1.0, 3.0, 4.0, 2.0, np.nan])
    cols = np.array([0, 1, 2, 3, 4, 5], dtype=np.int64)
    b = assign_buckets(vals, cols, 2)
    # ascending ranks 0..4 -> floor(rank*2/5): ranks 0,1,2 -> bucket1; 3,4 -> bucket2
    assert b.tolist() == [2, 1, 1, 2, 1, 0]
    b4 = assign_buckets(vals, cols, 4)
    assert b4[5] == 0 and set(b4[:5].tolist()) <= {1, 2, 3, 4}
    # all buckets populated contiguously
    assert sorted(set(b4[:5].tolist())) == [1, 2, 3, 4]


def test_double_sort_selects_primary_secondary_cell() -> None:
    n = 120
    symbols = ["000001", "000002", "000003", "000004"]
    closes = {s: [float(i + 1) for i in range(n)] for i, s in enumerate(symbols)}
    # per-symbol amount levels give secondary ordering sym2 < sym4 < sym3 < sym1
    amt_by_sym = {"000001": 40.0, "000002": 10.0, "000003": 30.0, "000004": 20.0}
    bars = _bars(
        symbols, DATES, closes,
        amounts={s: [amt_by_sym[s] * 1e6] * n for s in symbols},
    )
    cfg = _cfg(
        start_idx=25,
        strategy="double_sort",
        double_sort_primary_factor="raw_close",
        double_sort_secondary_factor="amount_mean_20",
        double_sort_buckets=2,
        double_sort_primary_bucket=1,
        double_sort_secondary_bucket=1,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg)
    buys = [t for t in res.trades.to_dicts() if t["side"] == "BUY"]
    assert buys
    assert {t["symbol"] for t in buys} == {"000002"}
    # cell (2, 2): primary bucket2 = {sym3, sym4}; secondary bucket2 = {sym3, sym1} -> sym3
    cfg2 = _cfg(
        start_idx=25, strategy="double_sort",
        double_sort_primary_factor="raw_close",
        double_sort_secondary_factor="amount_mean_20",
        double_sort_buckets=2, double_sort_primary_bucket=2, double_sort_secondary_bucket=2,
        max_weight=1.0, cash_buffer=0.0,
    )
    res2 = _run(bars, symbols, cfg2)
    assert {t["symbol"] for t in res2.trades.to_dicts() if t["side"] == "BUY"} == {"000003"}


def test_top_percentile_selection() -> None:
    n = 120
    symbols = ["000001", "000002", "000003", "000004"]
    closes = {s: [float(i + 1) for i in range(n)] for i, s in enumerate(symbols)}
    bars = _bars(symbols, DATES, closes)
    cfg = _cfg(
        start_idx=25,
        strategy="single_factor_bottom",
        factor="raw_close",
        top_n=0,
        top_percentile=50.0,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg)
    buys = [t for t in res.trades.to_dicts() if t["side"] == "BUY"]
    assert {t["symbol"] for t in buys} == {"000001", "000002"}  # lowest 50% price


def _match_bars() -> tuple[pl.DataFrame, list[str], dict]:
    n = 120
    symbols = [f"00000{i}" for i in range(1, 7)]
    closes = {s: [10.0] * n for s in symbols}
    amounts = {
        "000001": [5e5] * n, "000002": [6e5] * n, "000003": [7e5] * n,
        "000004": [8e5] * n, "000005": [9e5] * n, "000006": [10e5] * n,
    }
    bars = _bars(symbols, DATES, closes, amounts=amounts)
    # market caps: bucket1 = sym1..4 (shares 10,11,12,13), bucket2 = sym5,6 (100,110)
    ref = {
        "share_capital": pl.DataFrame(
            [
                {"symbol": "000001", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 10.0, "float_shares": 5.0, "is_estimated": False},
                {"symbol": "000002", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 11.0, "float_shares": 5.0, "is_estimated": False},
                {"symbol": "000003", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 12.0, "float_shares": 5.0, "is_estimated": False},
                {"symbol": "000004", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 13.0, "float_shares": 5.0, "is_estimated": False},
                {"symbol": "000005", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 100.0, "float_shares": 5.0, "is_estimated": False},
                {"symbol": "000006", "effective_date": DATES[0], "available_date": DATES[0],
                 "total_shares": 110.0, "float_shares": 5.0, "is_estimated": False},
            ]
        ),
        "float_shares_daily": pl.DataFrame(),
        "list_dates": pl.DataFrame([{"symbol": s, "list_date": DATES[0]} for s in symbols]),
        "calendar": DATES,
    }
    return bars, symbols, ref


def test_matched_random_matches_market_cap_bucket_and_is_deterministic() -> None:
    bars, symbols, ref = _match_bars()
    cfg = _cfg(
        start_idx=25,
        strategy="matched_random",
        match_variables=("market_cap",),
        match_buckets=2,
        random_seed=7,
        top_n=1,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg, factor_reference=ref)
    first_buys = sorted(
        t["symbol"] for t in res.trades.to_dicts()
        if t["side"] == "BUY" and t["date"] == DATES[25]
    )
    # low-liquidity target is 000001 (smallest amount); cap bucket1 = {000001,000002,000003};
    # peers in bucket1 excluding target are 000002/000003; picks one of them.
    assert len(first_buys) == 1 and first_buys[0] in {"000002", "000003"}
    mr = res.info["matched_random"]
    assert mr["rebalances"] >= 1 and mr["exact"] >= 1 and mr["fallback_uniform"] == 0
    # deterministic for same seed
    res2 = _run(bars, symbols, cfg, factor_reference=ref)
    assert sorted(
        t["symbol"] for t in res2.trades.to_dicts()
        if t["side"] == "BUY" and t["date"] == DATES[25]
    ) == first_buys


def test_matched_random_industry_requires_data_and_matches_same_industry() -> None:
    bars, symbols, ref = _match_bars()
    # industries: sym1,3,5 = C1; sym2,4,6 = C2
    ind_rows = []
    for i, s in enumerate(symbols, start=1):
        ind_rows.append({
            "symbol": s, "date": DATES[0], "industry_code": "C1" if i % 2 == 1 else "C2",
        })
    ref_ind = {**ref, "industry_csrc": pl.DataFrame(ind_rows)}
    cfg = _cfg(
        start_idx=25,
        strategy="matched_random",
        match_variables=("industry",),
        random_seed=1,
        top_n=2,
        max_weight=0.5,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg, factor_reference=ref_ind)
    first_buys = sorted(
        t["symbol"] for t in res.trades.to_dicts()
        if t["side"] == "BUY" and t["date"] == DATES[25]
    )
    # targets 000001 (C1) and 000002 (C2); one peer drawn from each same-industry pool
    assert len(first_buys) == 2
    assert first_buys[0] not in {"000001", "000002"} and first_buys[1] not in {"000001", "000002"}
    ind_by_sym = {r["symbol"]: r["industry_code"] for r in ind_rows}
    assert sorted(ind_by_sym[s] for s in first_buys) == ["C1", "C2"]
    assert {ind_by_sym[s] for s in first_buys} == {"C1", "C2"}
    from quantlab.errors import BacktestError

    with pytest.raises(BacktestError, match="industry_csrc"):
        _run(bars, symbols, cfg, factor_reference=ref)


def test_matched_random_nearest_distance_max_is_max_not_sum() -> None:
    """Regression: across multiple rebalances distance_max must be the maximum
    per-rebalance distance (bounded by 1), not the sum over rebalances."""
    bars, symbols, ref = _match_bars()
    cfg = _cfg(
        start_idx=25,
        strategy="matched_random",
        match_variables=("market_cap",),
        match_method="nearest",
        match_max_distance=0.25,
        match_target_factor="market_cap",
        random_seed=7,
        top_n=1,
        max_weight=1.0,
        cash_buffer=0.0,
    )
    res = _run(bars, symbols, cfg, factor_reference=ref)
    mr = res.info["matched_random"]
    assert mr["rebalances"] > 1
    assert mr["distance_max"] <= 1.0
    # identical cross-section each rebalance: max(0.1) < sum(0.2) across 2 rebalances
    assert mr["distance_max"] < mr["distance_sum"]


# ------------------------------------ store-level wiring regressions (3.2)
def _save_partitions(store, dataset: str, frame: pl.DataFrame, *, provider: str) -> None:
    from quantlab.providers.base import FetchResult

    for sym in frame["symbol"].unique().to_list():
        part = frame.filter(pl.col("symbol") == sym)
        store.save_fetch_result(
            FetchResult(dataset=dataset, standard=part, calls=[]),
            run_id=f"seed_{dataset}",
            provider_id=f"synthetic_test:{provider}",
            partition_key=f"symbol={sym}",
        )


def _synthetic_phase32_store(tmp_path):
    from quantlab.config import Settings
    from quantlab.storage.store import DataStore
    from tests.helpers import seed_portfolio_synthetic_store

    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    seed = seed_portfolio_synthetic_store(store)
    return store, seed["provider"]


def test_single_run_from_store_wires_market_cap_reference(tmp_path) -> None:
    """run_portfolio_from_store must load PIT share capital for market-cap factors."""
    from quantlab.portfolio.runner import run_portfolio_from_store

    store, prov = _synthetic_phase32_store(tmp_path)
    rows = []
    for i, sym in enumerate(prov.symbols, start=1):
        rows.append(
            {
                "symbol": sym,
                "effective_date": prov.start,
                "announcement_date": prov.start,
                "available_date": prov.start,
                "total_shares": float(i * 1000),
                "float_shares": float(i * 500),
                "free_float_shares": None,
                "change_reason": "synthetic_test",
                "source": "synthetic_test:share_capital",
                "retrieved_at": "2026-01-01T00:00:00+00:00",
                "is_estimated": False,
            }
        )
    _save_partitions(store, "share_capital", pl.DataFrame(rows), provider="share_capital")
    cfg = PortfolioConfig(
        strategy="single_factor_bottom",
        factor="market_cap",
        top_n=1,
        start_date=dt.date(2024, 3, 1),
        end_date=dt.date(2024, 6, 25),
        warmup_calendar_days=90,
        min_listing_days=0,
        rebalance="every_n",
        rebalance_every_n=20,
        max_weight=1.0,
        cash_buffer=0.0,
        commission_rate=0.0,
        min_commission=0.0,
        stamp_duty_mode="off",
        transfer_fee_mode="off",
        slippage_mode="off",
        benchmark_index="000300",
        limit_price_model="off",
        enforce_limit_status=False,
        exclude_st=False,
        exclude_suspended=False,
        exclude_zero_volume=False,
        markets=("SH", "SZ"),
        delisted_policy="settle_last_close",
        random_seed=0,
    )
    res = run_portfolio_from_store(
        store, cfg, run_id="p32_test_mcap_single", generate_report=False
    )
    trades = pl.read_parquet(res.trades_path)
    first_buy = [t for t in trades.to_dicts() if t["side"] == "BUY"]
    assert first_buy, "market_cap strategy must trade once reference shares are wired"
    # smallest total_shares * close: 000001 (1000 * ~10) beats 000003 (3000 * ~16)
    assert first_buy[0]["symbol"] == "000001"
    assert res.input_hash


def test_batch_context_uses_task_specific_benchmark_index(tmp_path) -> None:
    """A task whose config.benchmark_index differs from the batch context must
    load that index's bars instead of filtering the context's default bars."""
    from quantlab.experiments.batch import BatchContext

    store, prov = _synthetic_phase32_store(tmp_path)
    idx_dates = list(prov.dates)
    base = 100.0
    rows = [
        {
            "symbol": "000905",
            "date": d,
            "open": base * (1.0 + 0.002 * i),
            "high": base * (1.01 + 0.002 * i),
            "low": base * (0.99 + 0.002 * i),
            "close": base * (1.0 + 0.002 * i),
            "volume": 1e8,
            "amount": 1e10,
            "pct_chg_pct": None,
            "turnover_rate_pct": None,
            "source": "synthetic_test:index_bars",
        }
        for i, d in enumerate(idx_dates)
    ]
    _save_partitions(store, "index_bars", pl.DataFrame(rows), provider="index_bars")
    ctx = BatchContext(
        store,
        start_date=dt.date(2024, 3, 1),
        end_date=dt.date(2024, 6, 25),
        warmup_calendar_days=90,
        benchmark_index="000300",
    )
    common = dict(
        start_date=dt.date(2024, 3, 1),
        end_date=dt.date(2024, 6, 25),
        top_n=3,
        rebalance="weekly",
        max_weight=0.5,
        cash_buffer=0.01,
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="historical",
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
        limit_price_model="theoretical",
        exclude_st=True,
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
        random_seed=1,
    )
    cfg_alt = PortfolioConfig(strategy="random_selection", benchmark_index="000905", **common)
    res_alt = ctx.run_backtest(cfg_alt, factor_window_mode="trading_days")
    idx_stats = (res_alt.benchmark_metrics or {}).get("index") or {}
    assert idx_stats.get("cumulative_return") is not None
    assert idx_stats.get("n_days", 0) > 0
    # default context benchmark unchanged for configs that use it
    cfg_def = PortfolioConfig(strategy="random_selection", benchmark_index="000300", **common)
    res_def = ctx.run_backtest(cfg_def, factor_window_mode="trading_days")
    def_stats = (res_def.benchmark_metrics or {}).get("index") or {}
    assert def_stats.get("cumulative_return") is not None
    assert def_stats.get("cumulative_return") != idx_stats.get("cumulative_return")


def test_single_run_from_store_wires_bao_st_history(tmp_path) -> None:
    """run_portfolio_from_store must load trading_status_history for bao/merged ST."""
    from quantlab.portfolio.runner import run_portfolio_from_store

    store, prov = _synthetic_phase32_store(tmp_path)
    rows = []
    for i, sym in enumerate(prov.symbols, start=1):
        rows.append(
            {
                "symbol": sym,
                "effective_date": prov.start,
                "announcement_date": prov.start,
                "available_date": prov.start,
                "total_shares": float(i * 1000),
                "float_shares": float(i * 500),
                "free_float_shares": None,
                "change_reason": "synthetic_test",
                "source": "synthetic_test:share_capital",
                "retrieved_at": "2026-01-01T00:00:00+00:00",
                "is_estimated": False,
            }
        )
    _save_partitions(store, "share_capital", pl.DataFrame(rows), provider="share_capital")
    tsh = pl.DataFrame(
        [
            {
                "symbol": "000001",
                "event_type": "st",
                "start_date": dt.date(2024, 1, 1),
                "end_date": dt.date(2024, 12, 31),
                "trading_days": 140,
                "source": "synthetic_test:baostock",
                "retrieved_at": "2026-01-01T00:00:00+00:00",
            }
        ]
    )
    _save_partitions(store, "trading_status_history", tsh, provider="trading_status_history")
    cfg = PortfolioConfig(
        strategy="single_factor_bottom",
        factor="market_cap",
        top_n=1,
        start_date=dt.date(2024, 3, 1),
        end_date=dt.date(2024, 6, 25),
        warmup_calendar_days=90,
        min_listing_days=0,
        rebalance="every_n",
        rebalance_every_n=20,
        max_weight=1.0,
        cash_buffer=0.0,
        commission_rate=0.0,
        min_commission=0.0,
        stamp_duty_mode="off",
        transfer_fee_mode="off",
        slippage_mode="off",
        benchmark_index="000300",
        limit_price_model="off",
        enforce_limit_status=False,
        exclude_st=True,
        exclude_suspended=False,
        exclude_zero_volume=False,
        st_data_source="bao",
        st_covered_exchanges=("SZ",),
        markets=("SH", "SZ"),
        delisted_policy="settle_last_close",
        random_seed=0,
    )
    res = run_portfolio_from_store(
        store, cfg, run_id="p32_test_bao_st_single", generate_report=False
    )
    trades = pl.read_parquet(res.trades_path)
    first_buy = [t for t in trades.to_dicts() if t["side"] == "BUY"]
    assert first_buy
    assert first_buy[0]["symbol"] != "000001"  # ST under BaoStock history
    assert first_buy[0]["symbol"] == "000002"


def test_batch_context_shared_caches_pin_custom_universe(tmp_path) -> None:
    """Warm caches from a full-universe run, then run a reduced universe_symbols
    task on the same BatchContext (Exp 4 leave-out pattern): no stale cache
    index mismatch and identical metrics to a fresh context."""
    from quantlab.experiments.batch import BatchContext

    store, prov = _synthetic_phase32_store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300")
    common = dict(
        start_date=start,
        end_date=end,
        strategy="low_liquidity",
        factor="amount_mean_20",
        top_n=2,
        rebalance="weekly",
        max_weight=0.5,
        cash_buffer=0.01,
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="historical",
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
        benchmark_index="000300",
        limit_price_model="theoretical",
        exclude_st=True,
        exclude_zero_volume=True,
        filter_exclude_recent_gap_days=5,
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
        random_seed=1,
    )
    cfg_full = PortfolioConfig(**common)
    ctx.run_backtest(cfg_full, factor_window_mode="trading_days")  # warm all caches
    keep = tuple(s for s in prov.symbols if s != "000001")
    cfg_sub = PortfolioConfig(universe_symbols=keep, **common)
    r_warm = ctx.run_backtest(cfg_sub, factor_window_mode="trading_days")
    fresh = BatchContext(store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300")
    r_fresh = fresh.run_backtest(cfg_sub, factor_window_mode="trading_days")
    for key in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "final_nav"):
        assert r_warm.metrics[key] == pytest.approx(r_fresh.metrics[key], rel=1e-12, abs=1e-12)
    assert "000001" not in set(r_warm.signals["symbol"].to_list())


def test_adv20_cap_zero_fills_missing_days_instead_of_rejecting() -> None:
    """A stock suspended on some prior days still has a (conservative) ADV20:
    missing days count as zero turnover; the order is capped, never rejected
    merely because the trailing window had missing bars."""
    n = 120
    closes = [10.0] * n
    amounts = [1e8] * n
    # two missing bars inside the 20-day window before the first execution (row 35)
    bars = _bars(["000001"], DATES, {"000001": closes}, amounts={"000001": amounts}, skip={"000001": {28, 29}})
    cfg = _cfg(
        start_idx=35,
        fill_model="adv20_amount_cap",
        max_participation=0.001,
        rebalance="every_n",
        rebalance_every_n=60,
    )
    res = _run(bars, ["000001"], cfg)
    trades = res.trades.to_dicts()
    first_day = [t for t in trades if t["date"] == DATES[35]]
    assert first_day, "buy on the first valid bar must not be rejected as liquidity"
    filled = sum(int(t["shares"]) for t in first_day if t["side"] == "BUY")
    # ADV = 18 valid days x 1e8 / 20 = 9e7 -> cap 0.1% = 90,000 CNY -> 9,000 shares
    assert 0 < filled <= 9_100
    em = res.info["execution_model"]
    assert em["adv_cap_rejected_orders"] == 0
    assert em["adv_cap_reduced_orders"] >= 1


def test_conservative_open_and_adv20_cap_take_tighter_cap() -> None:
    n = 120
    closes = [10.0] * n
    amounts = [1e8] * n
    volumes = [1e8] * n  # prior-day volume huge -> prev-volume cap not binding
    volumes[34] = 1_000  # prior-day volume on execution day = 1,000 shares -> cap = 1 share -> 0 lots
    volumes[35] = 1e8
    bars = _bars(
        ["000001"], DATES, {"000001": closes}, amounts={"000001": amounts}, volumes={"000001": volumes}
    )
    cfg = _cfg(
        start_idx=35,
        conservative_open=True,
        fill_model="adv20_amount_cap",
        max_participation=0.001,
        rebalance="every_n",
        rebalance_every_n=60,
    )
    res = _run(bars, ["000001"], cfg)
    first_day = [t for t in res.trades.to_dicts() if t["date"] == DATES[35]]
    # prior-day volume 1,000 x 0.1% = 1 share < 1 lot -> buy rejected; ADV cap (9,000 shares) is looser
    assert not first_day
    em = res.info["execution_model"]
    assert em["conservative_open"] is True


def test_shared_factor_date_cache_isolates_override_panels() -> None:
    """Two tasks with different override panels sharing a BatchContext-style
    factor_date_cache must select according to their own override, not reuse
    the first task's cached raw/override factor values (exp3 regression)."""
    n = 120
    closes = [10.0] * n
    bars = _bars(["000001", "000002"], DATES, {"000001": closes, "000002": closes})
    stock_list, delistings = _universe(["000001", "000002"])
    cfg = _cfg(
        start_idx=30,
        strategy="single_factor_bottom",
        factor="amount_mean_20",
        top_n=1,
        rebalance="every_n",
        rebalance_every_n=60,
    )
    dates = DATES
    panel_a = pl.DataFrame(
        {
            "symbol": ["000001"] * len(dates) + ["000002"] * len(dates),
            "date": dates + dates,
            "factor_value": [1.0] * len(dates) + [10.0] * len(dates),
        }
    )
    panel_b = pl.DataFrame(
        {
            "symbol": ["000001"] * len(dates) + ["000002"] * len(dates),
            "date": dates + dates,
            "factor_value": [10.0] * len(dates) + [1.0] * len(dates),
        }
    )
    factor_cache: dict = {}
    factor_date_cache: dict = {}

    def _run_override(panel: pl.DataFrame):
        return run_portfolio_backtest(
            bars,
            dates,
            cfg,
            stock_list=stock_list,
            delistings=delistings,
            all_trade_dates=dates,
            factor_cache=factor_cache,
            factor_date_cache=factor_date_cache,
            factor_panel_override=panel,
        )

    ra = _run_override(panel_a)
    rb = _run_override(panel_b)
    sel_a = set(ra.signals.filter(pl.col("selected"))["symbol"].unique().to_list())
    sel_b = set(rb.signals.filter(pl.col("selected"))["symbol"].unique().to_list())
    assert sel_a == {"000001"}
    assert sel_b == {"000002"}

    # Different reference bundles must not share cached factor panels either.
    from quantlab.portfolio.engine import _reference_signature

    assert _reference_signature(None) != _reference_signature({"a": pl.DataFrame({"x": [1]})})
