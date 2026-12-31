"""Phase 8.3.1 final review: multi-day V1/V2 replay from validated historical state (SYNTHETIC TEST DATA)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.execution_model import (
    load_prior_execution_state,
    replay_v1_v2,
    replay_v1_v2_multi_day,
)
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control", "random_top30_seed20260101",
]


def _pipe(store, ps) -> DailyPipeline:
    return DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps),
        config=PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )


def _freeze(ps, *, signal, target, targets):
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=signal, target_date=target, targets=targets, mode=MODE_REPLAY)


def _orig_agg(ps: PaperStore, day: dt.date) -> dict:
    rows = ps.fetchall("SELECT * FROM nav_history WHERE trading_date=? AND account_id LIKE 'P%'", (day.isoformat(),))
    return {
        "cash": round(sum(float(r["available_cash"]) + float(r["frozen_cash"]) + float(r["unsettled_cash"]) for r in rows), 2),
        "market_value": round(sum(float(r["market_value"]) for r in rows), 2),
        "equity": round(sum(float(r["total_equity"]) for r in rows), 2),
        "pnl": round(sum(float(r["daily_pnl"]) for r in rows), 2),
    }


class _DropBarData(MarketData):
    def __init__(self, store, drops):
        super().__init__(store)
        self._drops = set(drops)

    def stock_day(self, day, symbols=None):
        if day in self._drops:
            m = super().stock_day(day, symbols)
            for sym in list(m):
                if sym in ("000001",):
                    m.pop(sym, None)
            return m
        return super().stock_day(day, symbols)


def test_multiday_replay_hold_rebalance_v1_v2_identical_to_pipeline(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    d1, d2, d3 = cal[270], cal[271], cal[272]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    _freeze(ps, signal=cal[269], target=d1, targets={"000001": 0.5, "000002": 0.5})
    _freeze(ps, signal=d1, target=d2, targets={"000002": 0.5})  # rebalance: sell 000001, hold 000002
    pipe = _pipe(store, ps)
    for d in (d1, d2, d3):
        r = pipe.run(run_date=d)
        assert r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), r
    res = replay_v1_v2_multi_day(ps, pipe.data, d1.isoformat(), d3.isoformat())
    assert res["ok"] is True and res["schema"] == "quantlab.execution_replay_multi_day.v1"
    assert res["replay_class"] == "FIXED_ORDERS"
    assert res["calendar"] == [d1.isoformat(), d2.isoformat(), d3.isoformat()]
    # V1/V2 economics identical; only representation differs (execution_notional)
    diff = res["differences_v2_minus_v1"]
    for k in ("cash_total", "market_value_total", "equity_total", "pnl_total", "commission", "transfer_fee", "stamp_duty", "slippage_cost", "impact_cost", "n_trades"):
        assert diff[k] == pytest.approx(0.0, abs=0.01), (k, diff)
    assert diff["execution_notional"] < 0
    assert all(abs(d["equity_diff"]) <= 0.01 and abs(d["cash_diff"]) <= 0.01 for d in res["daily_differences_v2_minus_v1"])
    # day-by-day replay matches the actual pipeline accounting for the same frozen orders
    v2_daily = res["v2"]["daily"]
    assert v2_daily[0]["n_trades"] > 0 and v2_daily[1]["n_trades"] > 0  # buy day1; rebalance sells day2
    for row, d in zip(v2_daily, (d1, d2, d3), strict=True):
        orig = _orig_agg(ps, d)
        assert row["cash"] == pytest.approx(orig["cash"], abs=0.05), (d, row["cash"], orig)
        assert row["market_value"] == pytest.approx(orig["market_value"], abs=0.05)
        assert row["total_equity"] == pytest.approx(orig["equity"], abs=0.05)
        assert row["daily_pnl"] == pytest.approx(orig["pnl"], abs=0.05)
        assert row["reconciliation_all_pass"] is True
    # per-day fields required by the multi-day contract
    day2 = v2_daily[1]
    for key in ("cash", "market_value", "total_equity", "daily_pnl", "nav_aggregate", "commission", "transfer_fee", "stamp_duty", "slippage", "impact", "n_trades", "anomalies", "reconciliation_all_pass"):
        assert key in day2
    for aid in res["accounts"]:
        acct_day = day2["per_account"][aid]
        for key in ("cash", "market_value", "total_equity", "daily_pnl", "daily_return", "nav", "commission", "transfer_fee", "stamp_duty", "slippage", "impact", "turnover", "execution_anomalies", "reconciliation", "corporate_actions", "pending_orders_end"):
            assert key in acct_day, (aid, key)
    # single-day target replay uses the same prior snapshot and matches the multi-day day2 result
    single = replay_v1_v2(ps, pipe.data, d2.isoformat())
    assert single["ok"] is True
    assert single["prior_states"]["P001"]["source"] == "nav_history_snapshot"
    p1_single = single["v2"]["per_account"]["P001"]
    p1_multi = res["v2"]["days"]["P001"][1]
    assert p1_single["total_equity"] == pytest.approx(p1_multi["total_equity"], abs=0.05)
    assert res["v2"]["totals"]["n_trades"] == len(res["v2"]["fills"]) > 0
    # pre-inception range is rejected, never fabricated as flat days
    pre_day = (d1 - dt.timedelta(days=1)).isoformat()
    pre = replay_v1_v2_multi_day(ps, pipe.data, pre_day, pre_day)
    assert pre["ok"] is False and pre["status"] == "BEFORE_INCEPTION"


def test_multiday_replay_uses_prior_snapshot_not_current_positions_and_reports_unsupported(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    d1, d2 = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    _freeze(ps, signal=cal[269], target=d1, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipe(store, ps)
    for d in (d1, d2):
        assert pipe.run(run_date=d)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    before = replay_v1_v2(ps, pipe.data, d2.isoformat(), account_id="P001")
    assert before["ok"] is True
    eq_before = before["v2"]["per_account"]["P001"]["total_equity"]
    # Corrupt CURRENT positions/accounts (state after target date); historical snapshot before d2 is intact.
    with ps.transaction() as con:
        con.execute("UPDATE positions SET total_quantity=total_quantity+999 WHERE account_id='P001'")
        con.execute("UPDATE accounts SET total_equity='99999999.00', available_cash='88888888.00' WHERE account_id='P001'")
    after = replay_v1_v2(ps, pipe.data, d2.isoformat(), account_id="P001")
    assert after["ok"] is True
    assert after["v2"]["per_account"]["P001"]["total_equity"] == pytest.approx(eq_before, abs=0.01)
    # missing prior snapshot -> explicit UNSUPPORTED_PRIOR_STATE (never fabricated)
    with ps.transaction() as con:
        con.execute("DELETE FROM nav_history WHERE account_id='P002' AND trading_date<?", (d2.isoformat(),))
    st = load_prior_execution_state(ps, pipe.data, "P002", d2.isoformat())
    assert st["ok"] is False and st["status"] == "UNSUPPORTED_PRIOR_STATE"
    unsupported = replay_v1_v2(ps, pipe.data, d2.isoformat(), account_id="P002")
    assert unsupported["ok"] is False and unsupported["status"] == "UNSUPPORTED_PRIOR_STATE"
    multi_unsupported = replay_v1_v2_multi_day(ps, pipe.data, d2.isoformat(), d2.isoformat(), account_id="P002")
    assert multi_unsupported["ok"] is False and multi_unsupported["status"] == "UNSUPPORTED_PRIOR_STATE"
    # full strategy replay is explicitly unsupported rather than faked
    full = replay_v1_v2_multi_day(ps, pipe.data, d2.isoformat(), d2.isoformat(), account_id="P001", mode="full_strategy")
    assert full["ok"] is False and full["status"] == "UNSUPPORTED_FULL_STRATEGY_REPLAY"


def test_multiday_replay_cash_constraint_and_suspension_defer_recovery(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    d1, d2, d3 = cal[270], cal[271], cal[272]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    _freeze(ps, signal=cal[269], target=d1, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipe(store, ps)
    assert pipe.run(run_date=d1)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    # Add a huge buy order on day2 (cash insufficient) and a buy of 000001 (suspended/missing bar that day in replay data)
    with ps.transaction() as con:
        con.execute(
            """INSERT INTO orders (order_id, account_id, prediction_id, symbol, side, requested_quantity, filled_quantity, remaining_quantity, reference_price, order_type, status, trading_date, broker_model, target_weight, meta_json, created_at, updated_at)
               VALUES ('ord_huge_cash_test','P001',NULL,'000002','BUY',5000000,0,5000000,'10.00','MARKET_OPEN','SUBMITTED',?,'THEORETICAL_OPEN','1.0','{}',?,?)""",
            (d2.isoformat(), d2.isoformat(), d2.isoformat()),
        )
        con.execute(
            """INSERT INTO orders (order_id, account_id, prediction_id, symbol, side, requested_quantity, filled_quantity, remaining_quantity, reference_price, order_type, status, trading_date, broker_model, target_weight, meta_json, created_at, updated_at)
               VALUES ('ord_susp_test','P002',NULL,'000001','BUY',100,0,100,'10.00','MARKET_OPEN','SUBMITTED',?,'THEORETICAL_OPEN','0.01','{}',?,?)""",
            (d2.isoformat(), d2.isoformat(), d2.isoformat()),
        )
    drop_data = _DropBarData(store, drops=[d2])
    # Replay day2..day3 from the snapshot before day2 (day1 snapshot); day2 000001 missing bar defers to day3.
    res = replay_v1_v2_multi_day(ps, drop_data, d2.isoformat(), d3.isoformat())
    assert res["ok"] is True
    v1, v2 = res["v1"]["daily"][0], res["v2"]["daily"][0]
    day2 = res["v2"]["days"]["P001"][0]
    assert day2["reconciliation"]["status"] == "PASS"
    assert day2["available_cash"] >= 0.0
    anomalies2 = day2["execution_anomalies"]
    huge = [a for a in anomalies2 if a["order_id"] == "ord_huge_cash_test"]
    assert huge and huge[0]["filled_quantity"] < 5_000_000
    assert huge[0]["report_status"] in ("REJECTED", "PARTIALLY_FILLED")
    day2_p2 = res["v2"]["days"]["P002"][0]
    assert any(a["order_id"] == "ord_susp_test" and a["report_status"] == "DEFERRED" for a in day2_p2["execution_anomalies"])
    # pending deferred order carried to day3 and filled when the bar returns
    assert any(p["order_id"] == "ord_susp_test" for p in day2_p2["pending_orders_end"])
    day3_p2 = res["v2"]["days"]["P002"][1]
    assert any(f["order_id"] == "ord_susp_test" for f in day3_p2["fills"])
    assert abs(v1["total_equity"] - v2["total_equity"]) <= 0.01
    assert res["differences_v2_minus_v1"]["n_trades"] == 0.0


def test_multiday_replay_corporate_actions_and_cross_year(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    # synthetic 000001 ex-date is dates[60] (cash dividend + transfer shares)
    d1, d2 = cal[59], cal[60]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    _freeze(ps, signal=cal[58], target=d1, targets={"000001": 0.5})
    pipe = _pipe(store, ps)
    assert pipe.run(run_date=d1)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert pipe.run(run_date=d2)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    res = replay_v1_v2_multi_day(ps, pipe.data, d1.isoformat(), d2.isoformat())
    assert res["ok"] is True
    day2 = res["v2"]["days"]["P001"][1]
    ca = day2["corporate_actions"]
    assert any(c["symbol"] == "000001" and c["type"] == "cash_dividend" for c in ca)
    assert any(c["symbol"] == "000001" and c["type"] == "bonus_transfer" for c in ca)
    assert day2["reconciliation"]["status"] == "PASS"
    orig2 = _orig_agg(ps, d2)
    assert res["v2"]["daily"][1]["total_equity"] == pytest.approx(orig2["equity"], abs=0.05)
    assert res["v2"]["daily"][1]["cash"] == pytest.approx(orig2["cash"], abs=0.05)
    # cross-year continuous calendar replay with no orders (2024-12 -> 2025-01 in synthetic calendar)
    cy_ps, _, _ = make_paper_env(store, effective_from=cal[250], paper_path=tmp_path / "cy" / "paper.sqlite")
    cy_pipe = _pipe(store, cy_ps)
    # no predictions -> flat account; pipeline marks day1 so prior state exists for the range
    assert cy_pipe.run(run_date=cal[250])["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    cy = replay_v1_v2_multi_day(cy_ps, cy_pipe.data, cal[250].isoformat(), cal[300].isoformat())
    assert cy["ok"] is True
    assert cy["calendar"][0].startswith("2024-12") and cy["calendar"][-1].startswith("2025-")
    assert {d[:4] for d in cy["calendar"]} == {"2024", "2025"}
    assert len(cy["calendar"]) == 51
    assert cy["differences_v2_minus_v1"]["equity_total"] == pytest.approx(0.0, abs=0.01)
    assert all(d["reconciliation"] == {"cash_identity_ok": True, "equity_identity_ok": True, "status": "PASS"} or d["reconciliation"]["status"] == "PASS" for d in cy["v2"]["days"][cy["accounts"][0]])
    # non-trading day (weekend) is explicitly rejected, not replayed/fabricated
    weekend = next(d for d in (dt.date(2025, 1, 4), dt.date(2025, 1, 5)) if d not in prov.dates)
    wk = replay_v1_v2_multi_day(cy_ps, cy_pipe.data, weekend.isoformat(), weekend.isoformat())
    assert wk["ok"] is False and wk["status"] == "NO_TRADING_DAYS"


class _DelistData(MarketData):
    def __init__(self, store, delist_symbol, day):
        super().__init__(store)
        self._sym = delist_symbol
        self._day = day

    def delisting_status(self, symbol, day):
        if symbol == self._sym and day >= self._day:
            return "DELISTED"
        return super().delisting_status(symbol, day)

    def last_valid_close(self, symbol, day):
        rows = self.stock_day(day - dt.timedelta(days=1), [symbol])
        b = rows.get(symbol) or {}
        return (float(b.get("close")) if b.get("close") is not None else 0.0, day - dt.timedelta(days=1))


def test_multiday_replay_carries_prior_pending_sell_filled_after_start_and_settles_delisting(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    d1, d2 = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    _freeze(ps, signal=cal[269], target=d1, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipe(store, ps)
    assert pipe.run(run_date=d1)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    p1_qty = ps.fetchone("SELECT total_quantity FROM positions WHERE account_id='P001' AND symbol='000001'")["total_quantity"]
    # Insert a prior-day SELL order that was actually FILLED on d2 (current status FILLED) — must be
    # recovered as-of from requested - filled_before, not missed because current status is terminal.
    with ps.transaction() as con:
        con.execute(
            """INSERT INTO orders (order_id, account_id, prediction_id, symbol, side, requested_quantity, filled_quantity, remaining_quantity, reference_price, average_fill_price, order_type, status, trading_date, broker_model, target_weight, meta_json, created_at, updated_at)
               VALUES ('ord_prior_sell_d2','P001',NULL,'000001','SELL',?,?,0,'10.00','10.00','MARKET_OPEN','FILLED',?,'THEORETICAL_OPEN','0.5','{}',?,?)""",
            (p1_qty, p1_qty, d1.isoformat(), d1.isoformat(), d2.isoformat()),
        )
    res = replay_v1_v2_multi_day(ps, pipe.data, d2.isoformat(), d2.isoformat(), account_id="P001")
    assert res["ok"] is True
    day2 = res["v2"]["days"]["P001"][0]
    fills = [f for f in day2["fills"] if f["order_id"] == "ord_prior_sell_d2"]
    assert fills and fills[0]["quantity"] == p1_qty and fills[0]["side"] == "SELL"
    assert day2["reconciliation"]["status"] == "PASS"
    assert not any(a["order_id"] == "ord_prior_sell_d2" and a["report_status"] == "REJECTED" for a in day2["execution_anomalies"])
    # Delisting settlement on d2: holding 000001 delisted -> settled to cash at last close with haircut, removed.
    dd = _DelistData(store, "000001", d2)
    del_res = replay_v1_v2_multi_day(ps, dd, d2.isoformat(), d2.isoformat(), account_id="P001")
    assert del_res["ok"] is True
    day2d = del_res["v2"]["days"]["P001"][0]
    assert any(c["symbol"] == "000001" and c["type"] == "delisting_settlement" for c in day2d["corporate_actions"])
    assert "000001" not in day2d["positions_end"]
    assert day2d["reconciliation"]["status"] == "PASS"
