"""Portfolio backtest engine tests (synthetic TEST DATA).

Covers next-open execution, look-ahead / survivorship bias, trading rules
(limit prices, suspension, T+1, lots, cash, liquidity cap), accounting
(dividends, bonus shares, delisted / long-suspended valuation), portfolio
rules (equal weight, max weight, ranking ties, min/max positions, custom
weights, no-churn rebalances, determinism) and an explicitly hand-computed
3-stock / 30-trading-day reference scenario that does NOT use engine output as
its expected values.
"""

from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.engine import run_portfolio_backtest
from tests.helpers import n_business_days

DATES = n_business_days(dt.date(2024, 1, 2), 30)


def _frame(
    symbols: list[str],
    dates: list[dt.date],
    closes: dict[str, list[float]],
    *,
    opens: dict[str, list[float]] | None = None,
    volumes: dict[str, list[float]] | None = None,
    highs: dict[str, list[float]] | None = None,
    lows: dict[str, list[float]] | None = None,
    skip: set[tuple[str, int]] | None = None,
) -> pl.DataFrame:
    rows = []
    skip = skip or set()
    for sym in symbols:
        prev_close = None
        for i, d in enumerate(dates):
            if (sym, i) in skip:
                continue
            cl = float(closes[sym][i])
            if opens is not None:
                op = float(opens[sym][i])
            else:
                op = float(prev_close) if prev_close is not None else cl
            vol = float(volumes[sym][i]) if volumes is not None else 1_000_000.0
            hi = float(highs[sym][i]) if highs is not None else max(op, cl)
            lo = float(lows[sym][i]) if lows is not None else min(op, cl)
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "open": op,
                    "high": hi,
                    "low": lo,
                    "close": cl,
                    "volume": vol,
                    "amount": (op + cl) / 2.0 * vol,
                }
            )
            prev_close = cl
    return pl.DataFrame(rows)


def _universe_frames(specs: list[dict]) -> tuple[pl.DataFrame, pl.DataFrame]:
    stock_rows = []
    delist_rows = []
    for s in specs:
        base = {
            "symbol": s["symbol"],
            "name": s.get("name", s["symbol"]),
            "exchange": s.get("exchange", "SZ"),
            "board": s.get("board", "main"),
            "list_date": s.get("list_date", dt.date(2010, 1, 4)),
        }
        if s.get("delist_date"):
            delist_rows.append({**base, "delist_date": s["delist_date"]})
        else:
            stock_rows.append(base)
    stock_schema = {
        "symbol": pl.String,
        "name": pl.String,
        "exchange": pl.String,
        "board": pl.String,
        "list_date": pl.Date,
    }
    delist_schema = {**stock_schema, "delist_date": pl.Date}
    return (
        pl.DataFrame(stock_rows, schema=stock_schema) if stock_rows else pl.DataFrame(schema=stock_schema),
        pl.DataFrame(delist_rows, schema=delist_schema) if delist_rows else pl.DataFrame(schema=delist_schema),
    )


def _base_cfg(**overrides: object) -> PortfolioConfig:
    base: dict[str, object] = {
        "start_date": DATES[10],
        "end_date": DATES[-1],
        "initial_capital": 100_000.0,
        "rebalance": "every_n",
        "rebalance_every_n": 10,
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
        "t_plus_one": True,
        "warmup_calendar_days": 90,
        "delisted_policy": "frozen_last_close",
    }
    base.update(overrides)
    return PortfolioConfig(**base)


def _run(bars: pl.DataFrame, specs: list[dict], cfg: PortfolioConfig, **kwargs: object):
    stock_list, delistings = _universe_frames(specs)
    return run_portfolio_backtest(
        bars,
        DATES,
        cfg,
        stock_list=stock_list,
        delistings=delistings,
        all_trade_dates=DATES,
        **kwargs,
    )


# --------------------------------------------------------------------------
# 1. Hand-computed reference scenario (independent expected values)
# --------------------------------------------------------------------------
def _hand_fixture():
    """3 stocks, 30 trading days; window = DATES[10..29]; rebalance on rows 0 and 10.

    Entry: d10 (2024-01-16) open; second rebalance: d20 (2024-01-30) open.
    A=000001 (SZ main), B=600000 (SH main), C=300001 (SZ ChiNext).
    """
    a = [10.0] * 10 + [10.5, 10.8, 11.0, 11.0, 11.0] + [9.0] * 5 + [9.5] + [9.5] * 9
    # indices: 0..9 warmup; 10 close 10.5; 11=10.8; 12..14=11.0; 15 ex-date close 9.0;
    # 16..19 close 9.0; 20 close 9.5; 21..29 9.5
    assert len(a) == 30
    a_opens = list(a)
    a_opens[10] = 10.0
    a_opens[15] = 9.5
    a_opens[20] = 9.0
    b = [10.0] * 20 + [10.4] * 10
    c = [10.0] * 20 + [10.2] * 10
    b_opens = list(b)
    c_opens = list(c)
    b_opens[20] = 10.0
    c_opens[20] = 10.0
    closes = {"000001": a, "600000": b, "300001": c}
    opens = {"000001": a_opens, "600000": b_opens, "300001": c_opens}
    bars = _frame(["000001", "600000", "300001"], DATES, closes, opens=opens)
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
        {"symbol": "300001", "exchange": "SZ", "board": "chinext"},
    ]
    return bars, specs


def test_hand_computed_reference_three_stocks_no_costs() -> None:
    bars, specs = _hand_fixture()
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "600000": 0.3, "300001": 0.2},
    )
    # Corporate action on A: ex-date d15 (2024-01-29 index check below), cash 0.2, transfer 0.2,
    # pay date d18 (three trading days later).
    ex_date = DATES[15]
    pay_date = DATES[18]
    divs = pl.DataFrame(
        {
            "symbol": ["000001"],
            "ex_date": [ex_date],
            "record_date": [DATES[14]],
            "pay_date": [pay_date],
            "cash_dividend_per_share": [0.2],
            "bonus_shares_per_share": [0.0],
            "transfer_shares_per_share": [0.2],
        }
    )
    res = _run(bars, specs, cfg, stock_dividends=divs)

    # Trade sequence (independent hand calculation):
    # d10 open: equity 100000 -> A 50000/10=5000 sh, B 30000/10=3000, C 20000/10=2000; cash 0.
    # d15 ex: A 5000 -> 6000 sh (transfer 0.2); dividend 5000*0.2=1000 held receivable; NAV unchanged
    #         (6000*9.0 + 1000 + 3000*10 + 2000*10 = 105000).
    # d18 pay: cash += 1000.
    # d20 open equity = 6000*9 + 3000*10 + 2000*10 + 1000 = 105000.
    #   A target 52500/9 = 5833.3 -> 5800 sh (sell 200); B 31500/10 -> 3100 (buy 100);
    #   C 21000/10 -> 2100 (buy 100). Cash = 1000 + 1800 - 1000 - 1000 = 800.
    # d20 close NAV = 5800*9.5 + 3100*10.4 + 2100*10.2 + 800 = 109560. Flat afterwards.
    trades = res.trades
    assert trades.height == 6
    seq = [(str(r["date"]), r["symbol"], r["side"], int(r["shares"]), float(r["open_price"])) for r in trades.to_dicts()]
    assert seq == [
        (str(DATES[10]), "000001", "BUY", 5000, 10.0),
        (str(DATES[10]), "600000", "BUY", 3000, 10.0),
        (str(DATES[10]), "300001", "BUY", 2000, 10.0),
        (str(DATES[20]), "000001", "SELL", 200, 9.0),
        (str(DATES[20]), "600000", "BUY", 100, 10.0),
        (str(DATES[20]), "300001", "BUY", 100, 10.0),
    ]
    daily = res.daily
    by_date = {str(r["date"]): r for r in daily.to_dicts()}
    # day 10 close: A 5000*10.5 + B 30000 + C 20000
    assert by_date[str(DATES[10])]["nav"] == pytest.approx(102_500.0)
    # ex-date: NAV unchanged, dividend sits in receivable, cash still 0
    assert by_date[str(DATES[15])]["nav"] == pytest.approx(105_000.0)
    assert by_date[str(DATES[15])]["cash"] == pytest.approx(0.0)
    assert by_date[str(DATES[15])]["dividends_receivable"] == pytest.approx(1000.0)
    # pay date: receivable released to cash, cannot be spent before
    assert by_date[str(DATES[17])]["cash"] == pytest.approx(0.0)
    assert by_date[str(DATES[17])]["dividends_receivable"] == pytest.approx(1000.0)
    assert by_date[str(DATES[18])]["cash"] == pytest.approx(1000.0)
    assert by_date[str(DATES[18])]["dividends_receivable"] == pytest.approx(0.0)
    assert by_date[str(DATES[18])]["nav"] == pytest.approx(105_000.0)
    # final NAV and holdings
    assert by_date[str(DATES[29])]["nav"] == pytest.approx(109_560.0)
    assert by_date[str(DATES[29])]["cash"] == pytest.approx(800.0)
    positions = res.positions.filter(pl.col("date") == DATES[-1])
    held = {r["symbol"]: int(r["shares"]) for r in positions.to_dicts()}
    assert held == {"000001": 5800, "600000": 3100, "300001": 2100}
    # Accounting identity holds on every day (also checked inside the engine).
    for r in daily.to_dicts():
        assert r["nav"] == pytest.approx(r["cash"] + r["position_value"] + r["dividends_receivable"])
        assert r["cash"] >= 0
    # Newly purchased shares are not sellable on the buy day (T+1); next day they are.
    pos_d10 = res.positions.filter(pl.col("date") == DATES[10])
    assert all(int(r["sellable"]) == 0 for r in pos_d10.to_dicts())
    pos_d11 = res.positions.filter(pl.col("date") == DATES[11])
    assert all(int(r["sellable"]) == int(r["shares"]) for r in pos_d11.to_dicts())


def test_hand_computed_reference_three_stocks_with_costs() -> None:
    bars, specs = _hand_fixture()
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "600000": 0.25, "300001": 0.15},
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="fixed",
        stamp_duty_rate=0.001,
        transfer_fee_mode="fixed",
        transfer_fee_rate=0.00001,
    )
    divs = pl.DataFrame(
        {
            "symbol": ["000001"],
            "ex_date": [DATES[15]],
            "record_date": [DATES[14]],
            "pay_date": [DATES[18]],
            "cash_dividend_per_share": [0.2],
            "bonus_shares_per_share": [0.0],
            "transfer_shares_per_share": [0.2],
        }
    )
    res = _run(bars, specs, cfg, stock_dividends=divs)
    trades = res.trades.to_dicts()
    # Hand calculation (see docstring / test above for prices):
    # d10: A 5000@10 -> comm 15.00, transfer 0.50; B 2500@10 -> comm 7.50, transfer 0.25;
    #      C 1500@10 -> comm 5.00 (min), transfer 0.15. Cash = 100000 - 90028.40 = 9971.60.
    d10 = [r for r in trades if r["date"] == DATES[10]]
    assert [(r["symbol"], r["shares"], r["commission"], r["transfer_fee"]) for r in d10] == [
        ("000001", 5000, 15.0, 0.5),
        ("600000", 2500, 7.5, 0.25),
        ("300001", 1500, 5.0, 0.15),
    ]
    daily = {str(r["date"]): r for r in res.daily.to_dicts()}
    assert daily[str(DATES[10])]["cash"] == pytest.approx(9971.60)
    # d20 open equity = 6000*9 + 2500*10 + 1500*10 + 9971.60 + 1000 (dividend paid d18)
    #                 = 104971.60
    #   A target 52485.80/9 = 5831.8 -> 5800 sh, sell 200 @9: notional 1800, comm 5.00 (min),
    #     stamp 1.80, transfer round(0.018,2)=0.02 -> proceeds 1793.18.
    #   B target 26242.90/10 -> 2600 sh, buy 100 @10: notional 1000, comm 5.00, transfer 0.01.
    #   C target 15745.74/10 -> 1500 sh: unchanged, no order.
    d20 = [r for r in trades if r["date"] == DATES[20]]
    assert [(r["symbol"], r["side"], r["shares"], r["commission"], r["stamp_duty"], r["transfer_fee"]) for r in d20] == [
        ("000001", "SELL", 200, 5.0, 1.8, 0.02),
        ("600000", "BUY", 100, 5.0, 0.0, 0.01),
    ]
    # cash = 10971.60 + 1793.18 - 1005.01 = 11759.77
    assert daily[str(DATES[20])]["cash"] == pytest.approx(11759.77)
    # NAV d20 close = 5800*9.5 + 2600*10.4 + 1500*10.2 + 11759.77 = 109199.77
    assert daily[str(DATES[20])]["nav"] == pytest.approx(109_199.77)
    assert daily[str(DATES[29])]["nav"] == pytest.approx(109_199.77)
    assert daily[str(DATES[29])]["nav"] == pytest.approx(
        daily[str(DATES[29])]["cash"]
        + daily[str(DATES[29])]["position_value"]
        + daily[str(DATES[29])]["dividends_receivable"]
    )


def test_adjusted_returns_and_cash_dividends_not_double_counted() -> None:
    """Passing an adj_factors table must not change raw-price NAV/accounting."""
    bars, specs = _hand_fixture()
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "600000": 0.3, "300001": 0.2},
    )
    divs = pl.DataFrame(
        {
            "symbol": ["000001"],
            "ex_date": [DATES[15]],
            "record_date": [DATES[14]],
            "pay_date": [DATES[18]],
            "cash_dividend_per_share": [0.2],
            "bonus_shares_per_share": [0.0],
            "transfer_shares_per_share": [0.2],
        }
    )
    adj = pl.DataFrame(
        {
            "symbol": ["000001", "000001"],
            "effective_date": [dt.date(1900, 1, 1), DATES[15]],
            "hfq_factor": [1.0, 11.0 * 1.2 / (11.0 - 0.2)],  # total-return factor jump on ex-date
        }
    )
    res_plain = _run(bars, specs, cfg, stock_dividends=divs)
    res_adj = _run(bars, specs, cfg, stock_dividends=divs, adj_factors=adj)
    assert res_plain.trades.equals(res_adj.trades)
    assert res_plain.daily.equals(res_adj.daily)
    assert res_adj.daily["nav"][-1] == pytest.approx(109_560.0)


# --------------------------------------------------------------------------
# 2. Look-ahead / survivorship tests
# --------------------------------------------------------------------------
def _factor_fixture():
    """Two stocks with hand-designed reversal_5 history; start window at DATES[10]."""
    # A: d0..d4 = 10, d5..d9 = 9.0 (fell 10%), then flat 9.0
    # B: flat 10.0 throughout until d9, then ...
    a = [10.0] * 5 + [9.0] * 25
    b = [10.0] * 30
    bars = _frame(["000001", "600000"], DATES, {"000001": a, "600000": b})
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
    ]
    return bars, specs


def test_factor_selection_next_open_and_deterministic_ties() -> None:
    bars, specs = _factor_fixture()
    # At signal d9: A reversal_5 = -(9/10-1)=+0.10 > B 0.0 -> A selected top_n=1.
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=1,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=1.0,
    )
    res = _run(bars, specs, cfg)
    sig = res.signals.to_dicts()
    assert sig, "expected at least one signal"
    first = sig[0]
    assert first["symbol"] == "000001"
    # next-open execution: first rebalance executes on first window day DATES[10]
    # using the signal from the prior trading day DATES[9].
    first_exec = sorted({r["execution_date"] for r in sig})[0]
    assert first_exec == DATES[10]
    first_sig_date = sorted({r["date"] for r in sig})[0]
    assert first_sig_date == DATES[9]
    t0 = res.trades.to_dicts()[0]
    assert t0["date"] == DATES[10]
    assert t0["signal_date"] == DATES[9]
    assert t0["open_price"] == pytest.approx(9.0)  # execution at next open, never same close
    # 99% of 100000 at 9.0 = 11000 shares exactly
    assert t0["shares"] == 11000
    # Only one selected symbol per signal row; deterministic.
    assert {r["selected_count"] for r in sig} == {1}
    res2 = _run(bars, specs, cfg)
    assert res.trades.equals(res2.trades)
    assert res.daily.equals(res2.daily)
    assert res.signals.equals(res2.signals)

    # Tie-breaking: identical factor values -> smaller symbol wins deterministically.
    flat_bars = _frame(["600000", "000001"], DATES, {"000001": [10.0] * 30, "600000": [10.0] * 30})
    res_tie = _run(flat_bars, specs, cfg)
    assert {r["symbol"] for r in res_tie.signals.to_dicts()} == {"000001"}


def test_no_lookahead_truncation_and_future_price_change() -> None:
    bars, specs = _factor_fixture()
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=1,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=1.0,
    )
    full = _run(bars, specs, cfg)
    cutoff = DATES[20]
    # 1) Truncate future bars (keep full calendar): past signals/trades/NAV unchanged.
    trunc_bars = bars.filter(pl.col("date") <= cutoff)
    trunc = _run(trunc_bars, specs, cfg)
    f_daily = full.daily.filter(pl.col("date") <= cutoff)
    t_daily = trunc.daily.filter(pl.col("date") <= cutoff)
    assert f_daily.equals(t_daily)
    assert full.trades.filter(pl.col("date") <= cutoff).equals(
        trunc.trades.filter(pl.col("date") <= cutoff)
    )
    assert full.signals.filter(pl.col("execution_date") <= cutoff).equals(
        trunc.signals.filter(pl.col("execution_date") <= cutoff)
    )
    # 2) Modify future prices after cutoff: past trades / NAV identical.
    modified = bars.with_columns(
        pl.when(pl.col("date") > cutoff)
        .then(pl.col("close") * 3.0)
        .otherwise(pl.col("close"))
        .alias("close"),
    )
    mod = _run(modified, specs, cfg)
    assert mod.daily.filter(pl.col("date") <= cutoff).equals(f_daily)
    assert mod.trades.filter(pl.col("date") <= cutoff).equals(
        full.trades.filter(pl.col("date") <= cutoff)
    )
    # 3) Truncating the config window itself also leaves the past unchanged.
    cfg_cut = cfg.with_updates(end_date=cutoff)
    cut = _run(bars, specs, cfg_cut)
    assert cut.daily.equals(f_daily)


def test_future_listing_and_delisting_do_not_leak_into_past_selection() -> None:
    # F lists at DATES[16] and only trades from then; it becomes the strongest
    # reversal_5 name from signal DATES[21]. D has a large drop from d5 and delists
    # at DATES[24], so it must be selectable before that date and never on/after it.
    flat = [10.0] * 30
    d_closes = [10.0] * 5 + [5.0] * 25
    f_closes = [10.0] * 16 + [10.0, 8.0, 6.0, 5.0, 4.0] + [4.0] * 9
    bars = _frame(
        ["000001", "600000", "000002", "000003"],
        DATES,
        {
            "000001": flat,
            "600000": flat,
            "000002": f_closes,  # F: future listing (bars before list_date are dropped)
            "000003": d_closes,  # D: future delisting
        },
    )
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main", "list_date": DATES[16]},
        {"symbol": "000003", "exchange": "SZ", "board": "main", "delist_date": DATES[24]},
    ]
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=1,
        rebalance="daily",
        cash_buffer=0.01,
        max_weight=1.0,
    )
    res = _run(bars, specs, cfg)
    sig = res.signals.to_dicts()
    # Never selected before listing (F) or on/after delisting (D).
    assert not any(r["symbol"] == "000002" and r["date"] < DATES[16] for r in sig)
    assert not any(r["symbol"] == "000003" and r["date"] >= DATES[24] for r in sig)
    # D *is* selectable before its delist date (future delist info not used early).
    d_selected = [r for r in sig if r["symbol"] == "000003" and r["date"] < DATES[24]]
    assert d_selected, "delisted-later stock must remain selectable before delisting"
    assert min(r["date"] for r in d_selected) == DATES[9]
    # F's first factor observation is at signal DATES[21] (5 observations from list date);
    # it is selected from then on (execution at next open).
    f_selected = [r for r in sig if r["symbol"] == "000002"]
    assert f_selected and min(r["date"] for r in f_selected) >= DATES[21]
    # No buy trade for these symbols outside their listing window.
    for t in res.trades.to_dicts():
        if t["symbol"] == "000002":
            assert t["date"] <= DATES[-1] and t["date"] >= DATES[16]
        if t["symbol"] == "000003":
            assert t["date"] < DATES[24]


def test_future_corporate_action_does_not_change_past_decisions() -> None:
    bars, specs = _factor_fixture()
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=1,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=1.0,
    )
    cutoff = DATES[20]
    future_divs = pl.DataFrame(
        {
            "symbol": ["000001"],
            "ex_date": [DATES[25]],
            "record_date": [DATES[24]],
            "pay_date": [DATES[27]],
            "cash_dividend_per_share": [1.0],
            "bonus_shares_per_share": [0.2],
            "transfer_shares_per_share": [0.3],
        }
    )
    base = _run(bars, specs, cfg)
    with_ca = _run(bars, specs, cfg, stock_dividends=future_divs)
    assert base.daily.filter(pl.col("date") <= cutoff).equals(
        with_ca.daily.filter(pl.col("date") <= cutoff)
    )
    assert base.trades.filter(pl.col("date") <= cutoff).equals(
        with_ca.trades.filter(pl.col("date") <= cutoff)
    )
    assert base.signals.filter(pl.col("execution_date") <= cutoff).equals(
        with_ca.signals.filter(pl.col("execution_date") <= cutoff)
    )


# --------------------------------------------------------------------------
# 3. Trading rules
# --------------------------------------------------------------------------
def _limit_fixture(
    b_open_d11: float = 9.90,
    a_open_d11: float = 10.0,
    high_b_d11: float | None = None,
):
    """A is selected at signal DATES[9] (buy at DATES[10] open); B is selected at
    signal DATES[10] (attempted buy at DATES[11] open). A is sold at DATES[11] open.

    A: closes 10 (d0..d4), 8 (d5..d9), 10 (d10..d29) -> at d9 reversal_5 = (10-8)/10 = 0.2,
       at d10 reversal_5 = -(10/8-1) = -0.25.
    B: closes 10 (d0..d9), 9 (d10..d29) -> at d9 factor 0, at d10 factor +(10-9)/10 = 0.1.
    So A wins the d9 signal (exec d10) and B wins the d10 signal (exec d11).
    """
    a = [10.0] * 5 + [8.0] * 5 + [10.0] * 20
    b = [10.0] * 10 + [9.0] * 20
    assert len(a) == 30 and len(b) == 30
    closes = {"000001": a, "600000": b}
    opens = {
        "000001": [a[0]] + a[:-1],
        "600000": [b[0]] + b[:-1],
    }
    opens["000001"][11] = a_open_d11
    opens["600000"][11] = b_open_d11
    highs = None
    if high_b_d11 is not None:
        highs = {
            "000001": [max(o, c) for o, c in zip(opens["000001"], a, strict=True)],
            "600000": [max(o, c) for o, c in zip(opens["600000"], b, strict=True)],
        }
        highs["600000"][11] = high_b_d11
    bars = _frame(["000001", "600000"], DATES, closes, opens=opens, highs=highs)
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
    ]
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=1,
        rebalance="daily",
        cash_buffer=0.01,
        max_weight=1.0,
        enforce_limit_status=True,
        limit_price_model="theoretical",
        exclude_suspended=True,
        exclude_zero_volume=True,
    )
    return bars, specs, cfg


def test_limit_up_buy_blocked_and_daily_bar_high_not_conflated() -> None:
    # Signal DATES[10] picks B; DATES[11] open B = prev close 9 * 1.10 = 9.90 -> limit-up.
    bars, specs, cfg = _limit_fixture(b_open_d11=9.90, a_open_d11=10.0)
    res = _run(bars, specs, cfg)
    rej = res.rejected_orders.filter(pl.col("symbol") == "600000")
    assert rej.height == 1
    assert rej["reason"][0] == "limit_up"
    assert rej["side"][0] == "BUY"
    assert rej["status"][0] == "REJECTED"
    assert not any(
        t["symbol"] == "600000" and t["date"] == DATES[11] for t in res.trades.to_dicts()
    )
    # A is sold at DATES[11] open and is NOT blocked (10.0 is not limit-down vs prev close 10).
    assert any(
        t["symbol"] == "000001" and t["date"] == DATES[11] and t["side"] == "SELL"
        for t in res.trades.to_dicts()
    )
    # Intraday high touching limit-up is NOT treated as unfillable when the open is below it.
    bars2, specs2, cfg2 = _limit_fixture(b_open_d11=9.50, a_open_d11=10.0, high_b_d11=9.90)
    res2 = _run(bars2, specs2, cfg2)
    assert res2.rejected_orders.filter(pl.col("symbol") == "600000").height == 0
    fills = [
        t for t in res2.trades.to_dicts() if t["symbol"] == "600000" and t["date"] == DATES[11]
    ]
    assert fills and fills[0]["open_price"] == pytest.approx(9.50)


def test_limit_down_sell_blocked_holds_position() -> None:
    # DATES[11] open A = prev close 10 * 0.90 = 9.00 -> limit-down; the sell order is rejected.
    bars, specs, cfg = _limit_fixture(b_open_d11=9.0, a_open_d11=9.0)
    res = _run(bars, specs, cfg)
    rej_a = res.rejected_orders.filter((pl.col("symbol") == "000001") & (pl.col("side") == "SELL"))
    assert rej_a.height >= 1
    assert rej_a["reason"][0] == "limit_down"
    # A remains held after the blocked sell.
    pos = res.positions.filter((pl.col("date") == DATES[11]) & (pl.col("symbol") == "000001"))
    assert pos.height == 1 and int(pos["shares"][0]) > 0


def test_suspension_and_missing_bar_block_trading_and_carry_valuation() -> None:
    bars0, specs, cfg = _limit_fixture(b_open_d11=9.9, a_open_d11=10.0)
    # Zero-volume bar on DATES[11] for A (held, being sold) -> sell blocked as suspended.
    d11 = DATES[11]
    bars = bars0.with_columns(
        pl.when((pl.col("symbol") == "000001") & (pl.col("date") == d11))
        .then(pl.lit(0.0))
        .otherwise(pl.col("volume"))
        .alias("volume")
    )
    res = _run(bars, specs, cfg)
    rej = res.rejected_orders.filter(
        (pl.col("symbol") == "000001") & (pl.col("date") == d11) & (pl.col("side") == "SELL")
    )
    assert rej.height == 1 and rej["reason"][0] == "suspended_zero_volume"
    pos = res.positions.filter((pl.col("date") == d11) & (pl.col("symbol") == "000001"))
    assert pos.height == 1 and int(pos["shares"][0]) > 0
    # valuation carries the last valid close (DATES[10] close = 10.0)
    assert float(pos["mark_price"][0]) == pytest.approx(10.0)
    assert float(pos["close"][0]) == pytest.approx(10.0)

    # Missing bar variant on DATES[11]: sell rejected missing_bar, valuation carries close 10.0.
    bars_missing = bars0.filter(~((pl.col("symbol") == "000001") & (pl.col("date") == d11)))
    res_m = _run(bars_missing, specs, cfg)
    rej_m = res_m.rejected_orders.filter(
        (pl.col("symbol") == "000001") & (pl.col("date") == d11) & (pl.col("side") == "SELL")
    )
    assert rej_m.height == 1 and rej_m["reason"][0] == "missing_bar"
    pos_m = res_m.positions.filter((pl.col("date") == d11) & (pl.col("symbol") == "000001"))
    assert float(pos_m["mark_price"][0]) == pytest.approx(10.0)


def test_insufficient_cash_partial_fill_and_cash_never_negative() -> None:
    bars = _frame(
        ["000001", "600000"],
        DATES,
        {"000001": [10.0] * 30, "600000": [10.0] * 30},
    )
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
    ]
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "600000": 0.5},
        commission_rate=0.005,
        min_commission=5.0,
        rebalance="weekly",
    )
    res = _run(bars, specs, cfg)
    orders = {r["symbol"]: r for r in res.orders.to_dicts() if r["date"] == DATES[10]}
    # A: 5000 sh, notional 50000 + 250 commission = 50250 -> cash left 49750.
    assert orders["000001"]["status"] == "FILLED" and orders["000001"]["filled_shares"] == 5000
    # B requested 5000; affordable 4900 (49000 + 245 = 49245 <= 49750; 5000 costs 50250).
    assert orders["600000"]["status"] == "PARTIALLY_FILLED"
    assert orders["600000"]["requested_shares"] == 5000
    assert orders["600000"]["filled_shares"] == 4900
    assert orders["600000"]["reason"] == "insufficient_cash_reduced"
    assert all(r["cash"] >= 0 for r in res.daily.to_dicts())
    assert min(r["cash"] for r in res.daily.to_dicts()) >= 0.0


def test_min_commission_and_board_lot_rules_and_odd_lot_sell() -> None:
    # Custom weights 0.0505 of 100000 = 5050 target value at price 10 -> 505 shares.
    bars = _frame(
        ["600000", "688001", "920001"],
        DATES,
        {"600000": [10.0] * 30, "688001": [10.0] * 30, "920001": [10.0] * 30},
    )
    specs = [
        {"symbol": "600000", "exchange": "SH", "board": "main"},
        {"symbol": "688001", "exchange": "SH", "board": "star"},
        {"symbol": "920001", "exchange": "BJ", "board": "bse"},
    ]
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"600000": 0.0505, "688001": 0.0505, "920001": 0.0505},
        commission_rate=0.0001,
        min_commission=5.0,
    )
    res = _run(bars, specs, cfg)
    buys = {r["symbol"]: int(r["shares"]) for r in res.trades.to_dicts() if r["side"] == "BUY"}
    # main board: 100-share lots -> 500; STAR: min 200 then 1-share steps -> 505;
    # BSE: min 100 then 1-share steps -> 505.
    assert buys == {"600000": 500, "688001": 505, "920001": 505}
    # STAR buy notional = 5050 -> commission max(5, 0.505) = 5.00 (minimum applies).
    star_order = res.orders.filter(pl.col("symbol") == "688001").to_dicts()[0]
    assert star_order["commission"] == pytest.approx(5.0)
    # Disable board rules -> every board follows the configured 100-share lot.
    cfg_plain = cfg.with_updates(board_lot_rules=False)
    res_plain = _run(bars, specs, cfg_plain)
    buys_plain = {r["symbol"]: int(r["shares"]) for r in res_plain.trades.to_dicts() if r["side"] == "BUY"}
    assert buys_plain == {"600000": 500, "688001": 500, "920001": 500}

    # Odd-lot sell rules: price rises 10 -> 20 after a 1% transfer bonus at ex-date d15.
    # Daily rebalance, weight 0.5, cash_buffer 0.0:
    #   d10: buy 5000 sh @10 (cash 50000).
    #   d15 ex: shares 5000 -> 5050; open 10 -> target 5025 -> 5000, sell desired 50 -> 0 lots.
    #   d16 open 20: equity = 5050*20 + 50000 = 151000 -> target 3775 -> 3700 sh;
    #       reduce 1350 -> lot-aligned sell of 1300, leaving 3750 (50-share odd lot inside).
    #   d19 signal has zero volume -> excluded -> d20 open target 0 -> sell ALL 3750 in one
    #       order (odd-lot remainder closed with the position).
    a_closes = [10.0] * 15 + [20.0] * 15
    a_volumes = [1_000_000.0] * 30
    a_volumes[19] = 0.0
    bars_odd = _frame(
        ["600000"], DATES, {"600000": a_closes}, volumes={"600000": a_volumes}
    )
    specs_odd = [{"symbol": "600000", "exchange": "SH", "board": "main"}]
    divs = pl.DataFrame(
        {
            "symbol": ["600000"],
            "ex_date": [DATES[15]],
            "record_date": [DATES[14]],
            "pay_date": [DATES[18]],
            "cash_dividend_per_share": [0.0],
            "bonus_shares_per_share": [0.0],
            "transfer_shares_per_share": [0.01],
        }
    )
    cfg_odd = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"600000": 0.5},
        rebalance="daily",
        end_date=DATES[20],
    )
    res_odd = _run(bars_odd, specs_odd, cfg_odd, stock_dividends=divs)
    sells = res_odd.trades.filter(
        (pl.col("symbol") == "600000") & (pl.col("side") == "SELL")
    ).to_dicts()
    assert [(r["date"], r["shares"]) for r in sells] == [
        (DATES[16], 1300),
        (DATES[20], 3750),
    ]
    assert sells[-1]["shares"] % 100 != 0  # odd-lot remainder closed in one order
    final_pos = res_odd.positions.filter(pl.col("date") == DATES[20])
    assert final_pos.height == 0
    final_cash = res_odd.daily.filter(pl.col("date") == DATES[20])["cash"][0]
    # cash = 50000 + 1300*20 + 3750*20 = 151000
    assert final_cash == pytest.approx(151_000.0)


def test_prev_volume_cap_partial_fill_uses_prior_day_volume() -> None:
    volumes_a = [1_000_000.0] * 30
    volumes_a[9] = 10_000.0  # prior trading day volume known before d10 open
    volumes_a[10] = 10**9  # same-day volume is huge but must NOT be used for the open order
    bars = _frame(
        ["000001"],
        DATES,
        {"000001": [10.0] * 30},
        volumes={"000001": volumes_a},
    )
    specs = [{"symbol": "000001", "exchange": "SZ", "board": "main"}]
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5},
        fill_model="prev_volume_cap",
        max_participation=0.10,
        rebalance="every_n",
        rebalance_every_n=15,
    )
    res = _run(bars, specs, cfg)
    orders = res.orders.to_dicts()
    first = orders[0]
    assert first["date"] == DATES[10]
    # cap = 10,000 * 0.10 = 1000 shares; requested 5000; partial fill at the open.
    assert first["requested_shares"] == 5000
    assert first["filled_shares"] == 1000
    assert first["status"] == "PARTIALLY_FILLED"
    assert first["reason"] == "liquidity"
    assert res.trades.to_dicts()[0]["shares"] == 1000
    # Prior-day volume so small that 10% participation is below one 100-share lot ->
    # liquidity rejection (signal-day liquidity still passes the universe filter).
    vol_tiny = [1_000_000.0] * 30
    vol_tiny[9] = 50.0
    bars0 = _frame(["000001"], DATES, {"000001": [10.0] * 30}, volumes={"000001": vol_tiny})
    res0 = _run(bars0, specs, cfg)
    rej = res0.rejected_orders.to_dicts()
    assert rej and rej[0]["reason"] == "liquidity"


# --------------------------------------------------------------------------
# 4. Accounting / delisted / long suspension policies
# --------------------------------------------------------------------------
def test_delisting_and_long_suspension_valuation_policies() -> None:
    # D=000002 trades through d14, delist_date = d15, held from d10.
    d_closes = [10.0] * 14 + [10.0] + [10.0] * 15  # bar at d14 last; d15+ has no bar
    bars = _frame(
        ["000001", "000002"],
        DATES,
        {"000001": [10.0] * 30, "000002": d_closes},
        skip={("000002", i) for i in range(15, 30)},
    )
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main", "delist_date": DATES[15]},
    ]
    weights = {"000001": 0.5, "000002": 0.5}
    base = dict(
        strategy="custom_weights",
        weighting="custom",
        custom_weights=weights,
        rebalance="every_n",
        rebalance_every_n=10,
    )
    frozen = _run(bars, specs, _base_cfg(**base, delisted_policy="frozen_last_close"))
    haircut = _run(bars, specs, _base_cfg(**base, delisted_policy="haircut", delisted_haircut=0.5))
    zero = _run(bars, specs, _base_cfg(**base, delisted_policy="zero_write_off"))
    # All three invested 50000 in each at d10 open; D's last close is 10.0, so D contributes
    # 5000 * 10 = 50000 (frozen), 25000 (haircut 50%), or 0 (write-off) from d15 onwards.
    # 000001 stays at 10.00 with 5000 shares (50000) and 0 cash.
    f_daily = {str(r["date"]): r for r in frozen.daily.to_dicts()}
    h_daily = {str(r["date"]): r for r in haircut.daily.to_dicts()}
    z_daily = {str(r["date"]): r for r in zero.daily.to_dicts()}
    assert f_daily[str(DATES[29])]["nav"] == pytest.approx(100_000.0)
    assert h_daily[str(DATES[29])]["nav"] == pytest.approx(75_000.0)
    assert z_daily[str(DATES[29])]["nav"] == pytest.approx(50_000.0)
    # Frozen holding remains in positions with delisted_frozen=True mark_price 10.
    pos_f = frozen.positions.filter((pl.col("date") == DATES[29]) & (pl.col("symbol") == "000002")).to_dicts()
    assert pos_f and pos_f[0]["delisted_frozen"] is True and pos_f[0]["mark_price"] == pytest.approx(10.0)
    # Sell attempts on the delisted day are rejected as delisted_no_bar.
    rej = frozen.rejected_orders.filter((pl.col("symbol") == "000002") & (pl.col("date") == DATES[15]))
    # (d15 is a rebalance exec date only if every_n aligns; check the second rebalance d20)
    rej2 = frozen.rejected_orders.filter((pl.col("symbol") == "000002") & (pl.col("date") == DATES[20]))
    assert rej.height + rej2.height >= 1
    assert any(r["reason"] == "delisted_no_bar" for r in rej.to_dicts() + rej2.to_dicts())
    # No new purchase of a symbol on/after delist_date.
    assert not any(
        t["symbol"] == "000002" and t["date"] >= DATES[15] for t in frozen.trades.to_dicts()
    )

    # Long suspension without delisting: missing bars d15..d24, then resumes at d25.
    bars_susp = _frame(
        ["000001", "000002"],
        DATES,
        {"000001": [10.0] * 30, "000002": [10.0] * 30},
        skip={("000002", i) for i in range(15, 25)},
    )
    specs_susp = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main"},
    ]
    res_s = _run(bars_susp, specs_susp, _base_cfg(**base))
    s_daily = {str(r["date"]): r for r in res_s.daily.to_dicts()}
    # Missing bars carry the last close (10.0): no disappearance and no infinite drift.
    assert s_daily[str(DATES[16])]["nav"] == pytest.approx(100_000.0)
    pos_s = res_s.positions.filter((pl.col("date") == DATES[16]) & (pl.col("symbol") == "000002")).to_dicts()
    assert pos_s and pos_s[0]["delisted_frozen"] is False
    # On resumption day d25 a rebalance? every_n=10 -> exec days d10, d20, d30(out). The
    # suspended name could not be sold at d20 (missing_bar); it is valued at last close.
    assert s_daily[str(DATES[25])]["nav"] == pytest.approx(100_000.0)


# --------------------------------------------------------------------------
# 5. Portfolio construction rules
# --------------------------------------------------------------------------
def test_equal_weight_top_k_max_weight_and_max_positions() -> None:
    # 4 stocks with known reversal_5 ranking: A>B>C>D by drop size.
    def path(drop_pct: float) -> list[float]:
        return [10.0] * 5 + [round(10.0 * (1.0 - drop_pct), 4)] * 25

    closes = {
        "000001": path(0.20),
        "000002": path(0.15),
        "000003": path(0.10),
        "000004": path(0.05),
    }
    bars = _frame(list(closes), DATES, closes)
    specs = [{"symbol": s, "exchange": "SZ", "board": "main"} for s in closes]
    cfg = _base_cfg(
        strategy="single_factor_top",
        factor="reversal_5",
        top_n=3,
        max_weight=0.4,
        cash_buffer=0.01,
        rebalance="every_n",
        rebalance_every_n=10,
    )
    res = _run(bars, specs, cfg)
    sig = res.signals.filter(pl.col("date") == DATES[9]).to_dicts()
    assert [r["symbol"] for r in sig] == ["000001", "000002", "000003"]
    # equal weight target = min(0.4, 0.99/3=0.33) = 0.33 each
    assert all(r["target_weight"] == pytest.approx(0.33) for r in sig)
    buys = [r for r in res.trades.to_dicts() if r["date"] == DATES[10]]
    # equity 100000 -> 33000 per name at price 8.0/8.5/9.0 -> lots of 100
    expected = {
        "000001": round(33000 / 8.0 / 100) * 100,
        "000002": round(33000 / 8.5 / 100) * 100,
        "000003": round(33000 / 9.0 / 100) * 100,
    }
    got = {r["symbol"]: r["shares"] for r in buys}
    # floor (not round) to whole lots
    expected_floor = {
        "000001": int(33000 / 8.0 // 100 * 100),
        "000002": int(33000 / 8.5 // 100 * 100),
        "000003": int(33000 / 9.0 // 100 * 100),
    }
    assert got == expected_floor, (got, expected, expected_floor)
    pos = res.positions.filter(pl.col("date") == DATES[10]).to_dicts()
    assert len(pos) == 3
    assert all(r["weight"] <= 0.34 for r in pos)
    # max_weight binding: 2 names with max_weight 0.4 -> 40% each, 20% cash.
    cfg2 = cfg.with_updates(top_n=2, max_weight=0.4)
    res2 = _run(bars, specs, cfg2)
    sig2 = res2.signals.filter(pl.col("date") == DATES[9]).to_dicts()
    assert all(r["target_weight"] == pytest.approx(0.4) for r in sig2)
    assert res2.daily.filter(pl.col("date") == DATES[10])["position_weight"][0] == pytest.approx(0.8, abs=0.02)
    # max_positions caps top_n.
    cfg3 = cfg.with_updates(top_n=3, max_positions=2, max_weight=1.0)
    res3 = _run(bars, specs, cfg3)
    sig3 = res3.signals.filter(pl.col("date") == DATES[9]).to_dicts()
    assert [r["symbol"] for r in sig3] == ["000001", "000002"]


def test_min_positions_skips_rebalance_and_no_churn_repeat_rebalance() -> None:
    bars = _frame(["000001", "000002"], DATES, {"000001": [10.0] * 30, "000002": [10.0] * 30})
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main"},
    ]
    cfg = _base_cfg(
        strategy="equal_weight",
        rebalance="every_n",
        rebalance_every_n=5,
        min_positions=5,
        max_weight=1.0,
        cash_buffer=0.01,
    )
    res = _run(bars, specs, cfg)
    assert res.trades.height == 0
    assert res.info["selection"]["rebalances_skipped_min_positions"] > 0
    assert all(r["nav"] == pytest.approx(100_000.0) for r in res.daily.to_dicts())

    # No-churn: equal-weight with flat prices and daily rebalance trades only on day 0.
    cfg_flat = _base_cfg(
        strategy="equal_weight",
        rebalance="daily",
        max_weight=1.0,
        cash_buffer=0.01,
    )
    res_flat = _run(bars, specs, cfg_flat)
    trade_dates = sorted({t["date"] for t in res_flat.trades.to_dicts()})
    assert trade_dates == [DATES[10]]
    # repeat rebalance does not produce extra orders after the initial fill
    order_dates = sorted({o["date"] for o in res_flat.orders.to_dicts()})
    assert order_dates == [DATES[10]]


def test_custom_weight_validation_and_config_hash_stability() -> None:
    with pytest.raises(ValueError):
        PortfolioConfig(
            start_date=DATES[10], end_date=DATES[-1], strategy="custom_weights",
            weighting="custom", custom_weights={"000001": 0.6, "600000": 0.5}, cash_buffer=0.01,
        )
    with pytest.raises(ValueError):
        PortfolioConfig(
            start_date=DATES[10], end_date=DATES[-1], strategy="single_factor_top",
            factor="reversal_5", weighting="custom",
        )
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "600000": 0.5},
    )
    cfg2 = PortfolioConfig.from_dict(cfg.to_dict())
    assert cfg2 == cfg
    assert cfg2.config_hash() == cfg.config_hash()
    with pytest.raises(ValueError):
        _base_cfg(fill_model="prev_volume_cap", max_participation=0.0)
    with pytest.raises(ValueError):
        _base_cfg(min_positions=3, max_positions=2)


def test_rebalance_schedule_holiday_and_last_day_signal_not_filled() -> None:
    # Remove a Friday to emulate a holiday; weekly rebalance must use actual calendar.
    dates = [d for d in DATES if d != dt.date(2024, 1, 12)]
    bars = _frame(["000001", "600000"], dates, {"000001": [10.0] * len(dates), "600000": [10.0] * len(dates)})
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
    ]
    cfg = PortfolioConfig(
        start_date=dates[10],
        end_date=dates[-1],
        initial_capital=100_000.0,
        strategy="equal_weight",
        rebalance="weekly",
        max_weight=1.0,
        cash_buffer=0.01,
        commission_rate=0.0,
        min_commission=0.0,
        stamp_duty_mode="off",
        transfer_fee_mode="off",
        slippage_mode="off",
        benchmark_index="",
        enforce_limit_status=False,
        exclude_st=False,
        warmup_calendar_days=90,
    )
    stock_list, delistings = _universe_frames(specs)
    res = run_portfolio_backtest(
        bars, dates, cfg, stock_list=stock_list, delistings=delistings, all_trade_dates=dates
    )
    exec_dates = res.info["rebalance_execution_dates"]
    # Every execution date is a trading day and its signal date is the previous trading
    # day on the actual calendar (never an assumed Friday).
    cal = dates
    for ed in exec_dates:
        d = dt.date.fromisoformat(ed)
        assert d in cal
        prev_idx = cal.index(d) - 1
        assert prev_idx >= 0
    # Last day's signal is never filled: no trade/order after the last execution date,
    # and any signal dated the last day has no execution_date inside the window.
    last_day = dates[-1]
    assert all(t["date"] <= dt.date.fromisoformat(exec_dates[-1]) for t in res.trades.to_dicts())
    last_signals = res.signals.filter(pl.col("date") == last_day)
    assert last_signals.height == 0 or all(
        r["execution_date"] > last_day for r in last_signals.to_dicts()
    )
    # Orders/trades never exceed the window.
    assert max(t["date"] for t in res.trades.to_dicts()) <= last_day


def test_delisted_settlement_policy_recycles_capital_and_haircut_sensitivity() -> None:
    bars = _frame(
        ["000001", "000002"],
        DATES,
        {"000001": [10.0] * 30, "000002": [10.0] * 30},
        skip={("000002", i) for i in range(15, 30)},
    )
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main", "delist_date": DATES[15]},
    ]
    base = dict(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "000002": 0.5},
        rebalance="every_n",
        rebalance_every_n=10,
    )
    settle0 = _run(bars, specs, _base_cfg(**base, delisted_policy="settle_last_close", delisted_haircut=0.0))
    settle50 = _run(bars, specs, _base_cfg(**base, delisted_policy="settle_last_close", delisted_haircut=0.5))
    writeoff = _run(bars, specs, _base_cfg(**base, delisted_policy="zero_write_off"))

    # Default settlement at last close with 0% haircut: position removed, cash credited,
    # NAV continuous and capital is no longer trapped.
    d15 = {str(r["date"]): r for r in settle0.daily.to_dicts()}[str(DATES[15])]
    assert d15["nav"] == pytest.approx(100_000.0)
    assert d15["cash"] == pytest.approx(50_000.0)
    assert settle0.positions.filter(
        (pl.col("date") == DATES[15]) & (pl.col("symbol") == "000002")
    ).height == 0
    ca = settle0.corporate_actions.filter(
        (pl.col("event_type") == "delisted_settlement") & (pl.col("portfolio") == "strategy")
    ).to_dicts()
    assert len(ca) == 1
    assert ca[0]["shares_before"] == pytest.approx(5000.0)
    assert ca[0]["net_cash"] == pytest.approx(50_000.0)
    assert ca[0]["tax"] == pytest.approx(0.0)
    # At d20 the freed cash can be used only within the 50% weight of the surviving name;
    # no delisted holding remains and no repeated delisted sell rejections accumulate.
    assert settle0.positions.filter(pl.col("date") == DATES[29]).height == 1
    assert settle0.rejected_orders.filter(pl.col("reason") == "delisted_no_bar").height == 0

    # 50% haircut: NAV drops by 25% at settlement (5000 sh * 10 * 0.5 = 25000 lost).
    nav50 = {str(r["date"]): r for r in settle50.daily.to_dicts()}
    assert nav50[str(DATES[14])]["nav"] == pytest.approx(100_000.0)
    assert nav50[str(DATES[15])]["nav"] == pytest.approx(75_000.0)
    ca50 = settle50.corporate_actions.filter(
        (pl.col("event_type") == "delisted_settlement") & (pl.col("portfolio") == "strategy")
    ).to_dicts()
    assert ca50[0]["tax"] == pytest.approx(25_000.0)
    assert ca50[0]["net_cash"] == pytest.approx(25_000.0)

    # 100% write-off: settlement proceeds 0, NAV = surviving 50000 position.
    nav0 = {str(r["date"]): r for r in writeoff.daily.to_dicts()}
    assert nav0[str(DATES[15])]["nav"] == pytest.approx(50_000.0)
    assert writeoff.positions.filter(
        (pl.col("date") == DATES[29]) & (pl.col("symbol") == "000002")
    ).height == 0


def test_stale_valuation_haircut_applies_after_configured_missing_days() -> None:
    bars = _frame(
        ["000001", "000002"],
        DATES,
        {"000001": [10.0] * 30, "000002": [10.0] * 30},
        skip={("000002", i) for i in range(15, 25)},  # missing d15..d24, resumes d25
    )
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main"},
    ]
    # No delist_date (long suspension): 10 consecutive missing days -> 50% mark haircut,
    # restored when trading resumes (no position disappearance, no settlement).
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.5, "000002": 0.5},
        rebalance="every_n",
        rebalance_every_n=10,
        stale_valuation_days=10,
        stale_haircut=0.5,
    )
    res = _run(bars, specs, cfg)
    daily = {str(r["date"]): r for r in res.daily.to_dicts()}
    assert daily[str(DATES[14])]["nav"] == pytest.approx(100_000.0)
    assert daily[str(DATES[23])]["nav"] == pytest.approx(100_000.0)  # 9 missing days
    assert daily[str(DATES[24])]["nav"] == pytest.approx(75_000.0)  # 10th missing day
    pos24 = res.positions.filter(
        (pl.col("date") == DATES[24]) & (pl.col("symbol") == "000002")
    ).to_dicts()
    assert pos24 and pos24[0]["stale_days"] == 10 and pos24[0]["mark_price"] == pytest.approx(5.0)
    assert daily[str(DATES[25])]["nav"] == pytest.approx(100_000.0)  # resumed


def test_corporate_action_reconciliation_uses_adj_factor_ratio() -> None:
    """Missing/inconsistent stock_dividends rows are reconciled to adj_factors jumps.

    A: adj factor 1.0 -> 1.5 on ex-date with NO stock_dividends row (missing 10转5):
       derived transfer = 0.5; raw close 10 -> 6.6667; 4000 -> 6000 shares; value flat.
    B: adj factor 1.0 -> 1.1, stock_dividends wrongly says transfer 1.0 (10转10):
       reconciled to transfer = 0.1; raw close 10 -> 9.0909; 3500 -> 3850 shares; flat.
    C: adj factor varies (1.0 -> 1.05 at d10) but has no change on ex-date while
       stock_dividends has a share row -> row ignored; 2000 shares unchanged.
    """
    d15 = DATES[15]
    a_close = 10.0 / 1.5
    b_close = 10.0 / 1.1
    closes = {
        "000001": [10.0] * 15 + [a_close] * 15,
        "600000": [10.0] * 15 + [b_close] * 15,
        "000002": [10.0] * 30,
    }
    bars = _frame(["000001", "600000", "000002"], DATES, closes)
    specs = [
        {"symbol": "000001", "exchange": "SZ", "board": "main"},
        {"symbol": "600000", "exchange": "SH", "board": "main"},
        {"symbol": "000002", "exchange": "SZ", "board": "main"},
    ]
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"000001": 0.40, "600000": 0.35, "000002": 0.20},
        rebalance="every_n",
        rebalance_every_n=10,
    )
    divs = pl.DataFrame(
        {
            "symbol": ["600000", "000002"],
            "ex_date": [d15, d15],
            "record_date": [DATES[14], DATES[14]],
            "pay_date": [d15, d15],
            "cash_dividend_per_share": [0.0, 0.0],
            "bonus_shares_per_share": [0.0, 0.0],
            "transfer_shares_per_share": [1.0, 1.0],
        }
    )
    adj = pl.DataFrame(
        {
            "symbol": ["000001", "000001", "600000", "600000", "000002", "000002"],
            "effective_date": [dt.date(1900, 1, 1), d15, dt.date(1900, 1, 1), d15,
                               dt.date(1900, 1, 1), DATES[0]],
            "hfq_factor": [1.0, 1.5, 1.0, 1.1, 1.0, 1.05],
        }
    )
    res = _run(bars, specs, cfg, stock_dividends=divs, adj_factors=adj)
    # d10 open: equity 100000 -> A 4000 sh, B 3500 sh, C 2000 sh, cash 5000.
    # d15 ex-date: total-return-preserving share adjustments -> NAV stays 100000.
    daily = {str(r["date"]): r for r in res.daily.to_dicts()}
    assert daily[str(DATES[14])]["nav"] == pytest.approx(100_000.0)
    assert daily[str(d15)]["nav"] == pytest.approx(100_000.0)
    pos = {
        r["symbol"]: int(r["shares"])
        for r in res.positions.filter(pl.col("date") == DATES[16]).to_dicts()
    }
    assert pos == {"000001": 6000, "600000": 3850, "000002": 2000}
    ca = res.corporate_actions.filter(pl.col("portfolio") == "strategy").to_dicts()
    by_sym = {r["symbol"]: r for r in ca}
    assert by_sym["000001"]["event_type"] == "bonus_shares"
    assert by_sym["000001"]["source"] == "adj_factors_ratio"
    assert by_sym["000001"]["derived"] is True
    assert by_sym["000001"]["shares_added"] == pytest.approx(2000.0)
    assert by_sym["600000"]["source"] == "adj_factors_ratio"
    assert by_sym["600000"]["shares_added"] == pytest.approx(350.0)
    assert "000002" not in by_sym  # non-adjusting share row ignored
    resolution = res.info["corporate_actions"]["resolution"]
    assert resolution["derived_from_factor"] == 1
    assert resolution["reconciled_from_factor"] == 1
    assert resolution["ignored_non_adjusting_share_rows"] == 1


def test_universe_board_filter() -> None:
    bars = _frame(
        ["600000", "688001"],
        DATES,
        {"600000": [10.0] * 30, "688001": [10.0] * 30},
    )
    specs = [
        {"symbol": "600000", "exchange": "SH", "board": "main"},
        {"symbol": "688001", "exchange": "SH", "board": "star"},
    ]
    cfg = _base_cfg(
        strategy="custom_weights",
        weighting="custom",
        custom_weights={"600000": 0.5, "688001": 0.5},
        boards=("star",),
    )
    res = _run(bars, specs, cfg)
    traded = {t["symbol"] for t in res.trades.to_dicts()}
    assert traded == {"688001"}
    assert res.info["selection"]["filter_reason_counts"].get("board_excluded") == 2
    assert res.info["universe_filters"]["boards"] == ["star"]
