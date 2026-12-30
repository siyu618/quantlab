"""Phase 7.1 independent-review regression tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.health import build_run_state, collect_health
from quantlab.operations.parity import (
    IndependentSignalBuilder,
    compare_sides,
    ref_size_orders,
)
from quantlab.paper.account import AccountService
from quantlab.paper.broker import BrokerConfig, PaperBroker
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.models import Trade
from quantlab.paper.pipeline import DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.signals import protocol_rebalance_config
from quantlab.paper.util import D, fnum
from tests.phase7_helpers import (
    freeze_simple_prediction,
    make_paper_env,
    seed_long_store,
)

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def test_t_plus_one_cash_settlement_impact_residual(tmp_path: Path) -> None:
    ps = PaperStore(tmp_path / "p.sqlite")
    svc = AccountService(ps, cash_settlement_days=1)
    svc.open_account(account_id="P001", strategy_id="x", strategy_version="1.0.0", initial_capital=100_000, inception_date="2024-01-02")
    svc.start_new_day("P001", "2024-01-02")
    buy = Trade("t1", "o1", "P001", "600000", "BUY", 1000, 10.0, 10000.0, 5.0, 0.0, 0.1, 5.0, 0.0, 5.1, "2024-01-02", "2024-01-02T09:30:00+08:00", "THEORETICAL_OPEN")
    svc.record_trade(buy)
    svc.start_new_day("P001", "2024-01-03")
    # sell with embedded impact_cost=2.0 (already reflected in price, must not reduce unsettled credit)
    sell = Trade("t2", "o2", "P001", "600000", "SELL", 1000, 9.98, 9980.0, 5.0, 4.99, 0.1, 5.0, 2.0, 12.09, "2024-01-03", "2024-01-03T09:30:00+08:00", "STRESS_EXECUTION")
    svc.record_trade(sell)
    acc = svc.get_account("P001")
    expected_unsettled = D("9980.00") - D("5.00") - D("4.99") - D("0.10")
    assert D(acc["unsettled_cash"]) == expected_unsettled
    # settle next day -> unsettled fully cleared (no stuck impact residual)
    svc.settle_cash("P001", "2024-01-04")
    acc2 = svc.get_account("P001")
    assert D(acc2["unsettled_cash"]) == D(0)
    assert svc.reconcile("P001", block_on_failure=False)["ok"]


def test_blocked_run_status_and_health_blocked_reason(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start, day2 = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=start)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    pipe = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False))
    r1 = pipe.run(run_date=start)
    assert r1["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash='999999999.00' WHERE account_id='P001'")
    r2 = pipe.run(run_date=day2)
    assert r2["status"] == "COMPLETED_WITH_ERRORS"
    rs = build_run_state(store, ps, run_id=r2["run_id"])
    assert rs["status"] == "COMPLETED_WITH_ERRORS"
    assert "P001" in (rs.get("blocked_accounts") or []) and rs["blocked_reason"]
    h = collect_health(store, "all", paper_store=ps)
    assert h["sections"]["paper"]["state"] == "BLOCKED" and h["overall_state"] == "BLOCKED"


def test_stale_days_step10_resume_does_not_double_increment(tmp_path: Path) -> None:
    import polars as pl

    from quantlab.storage.store import partition_key_for, write_parquet_atomic

    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[269], target_date=start, targets={"000001": 1.0}, mode="FORWARD_PAPER")
    pipe = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False))
    r1 = pipe.run(run_date=start)
    assert r1["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    day2 = cal[271]
    # remove 000001 bar on day2 and record actual suspension evidence -> readiness stays READY,
    # held position becomes stale-valued (readiness must not be bypassed by a coverage threshold)
    from quantlab import schemas
    pth = store.standard_path("stock_bars", partition_key_for("stock_bars", symbol="000001"))
    df = pl.read_parquet(pth)
    write_parquet_atomic(df.filter(pl.col("date") != day2), pth)
    susp = pl.DataFrame([{
        "symbol": "000001", "name": "SIM000001", "exchange": "SZ", "market": "sz_main",
        "suspend_start": day2, "suspend_end": day2, "resume_date": cal[272],
        "duration_label": "停牌", "reason": "synthetic test", "source": "synthetic_test:suspensions", "coverage_note": "test",
    }], schema=schemas.SPECS["suspensions"].schema)
    write_parquet_atomic(susp, store.standard_path("suspensions", partition_key_for("suspensions")))
    r2 = pipe.run(run_date=day2)
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "COMPLETED_WITH_ERRORS")
    stale_first = ps.scalar("SELECT stale_days FROM positions WHERE account_id='P001' AND symbol='000001'")
    assert stale_first == 1
    # simulate a crash/resume of step 10 (re-open step marker; nav row already exists)
    with ps.transaction() as con:
        con.execute("UPDATE run_steps SET status='RUNNING', gate_ok=1 WHERE run_id=? AND step_no=10", (r2["run_id"],))
    pipe.run(run_date=day2)
    stale_second = ps.scalar("SELECT stale_days FROM positions WHERE account_id='P001' AND symbol='000001'")
    assert stale_second == 1


def test_corporate_actions_refreshed_when_core_ready(tmp_path: Path) -> None:
    import polars as pl

    from quantlab.storage.store import partition_key_for, write_parquet_atomic

    store, prov = seed_long_store(tmp_path)
    day = prov.ex_000001
    ps, _, _ = make_paper_env(store, effective_from=day)
    pth = store.standard_path("adj_factors", partition_key_for("adj_factors", symbol="000001"))
    saved = pl.read_parquet(pth)
    write_parquet_atomic(saved.filter(pl.col("effective_date") != day), pth)
    calls: list[str] = []

    def updater(d, ds):
        calls.append(ds)
        if ds == "corporate_actions":
            write_parquet_atomic(saved, pth)
        return {"dataset": ds, "status": "succeeded"}

    res = run_daily_automation(
        store, run_date=day, mode="forward", paper_store=ps, auto_update=True, updater=updater,
        compute_signals=False, update_sleep_fn=lambda _: None, auto_catch_up=False, post_run=False,
    )
    assert "corporate_actions" in calls
    out3 = json.loads(ps.fetchone("SELECT outputs_json FROM run_steps WHERE run_id=? AND step_no=3", (res["run_id"],))["outputs_json"])
    assert out3.get("updated_datasets") == ["corporate_actions"]
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")


def test_protocol_legacy_fallback_fields_and_catchup_cap(tmp_path: Path) -> None:
    legacy_protocol = {"accounts": [{"rebalance_frequency": "weekly", "rebalance_every_n": 5}, {"rebalance_frequency": "weekly", "rebalance_every_n": 5}]}
    cfg = protocol_rebalance_config(legacy_protocol)
    assert cfg["frequency"] == "weekly" and cfg["every_n"] == 5 and cfg["source"] == "account_specs_fallback"
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=cal[270])
    # no prior completed runs and target far after effective -> catch-up is capped, not all history
    r = run_daily_automation(
        store, run_date=target, mode="forward", paper_store=ps, auto_update=False,
        compute_signals=False, auto_catch_up=True, max_catch_up_days=2, post_run=False,
        allow_before_close=True,
    )
    assert len(r.get("dates", [])) <= 3  # capped 2 missed + target
    assert "catch_up" in r["schema"] or r["status"] in ("CATCH_UP_DONE", "CATCH_UP_INCOMPLETE")


def test_post_run_recovery_after_crash_and_catchup_gate(tmp_path: Path) -> None:
    from quantlab.operations.automation import recover_post_run

    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[299], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    run_daily_automation(
        store, run_date=target, mode="forward", paper_store=ps, auto_update=False, compute_signals=False,
        allow_before_close=True, auto_catch_up=False, post_run=True,
    )
    summary_path = ps.path.parent / "runs" / f"automation_{target.isoformat()}.json"
    assert summary_path.exists()
    summary_path.unlink()  # simulate crash after COMPLETED before post-run summary persisted
    rec = recover_post_run(store, run_date=target, paper_store=ps, mode="forward")
    assert rec["status"] == "POST_RUN_RECOVERED" and rec["recovered"] is True and summary_path.exists()
    rec2 = recover_post_run(store, run_date=target, paper_store=ps, mode="forward")
    assert rec2["status"] == "POST_RUN_PRESENT"


def test_parity_pre_fix_l7_divergence_reproduced(tmp_path: Path) -> None:
    """Reproduce the pre-OMS-fix L7 fill divergence from broker arithmetic + parity comparison."""
    from quantlab.operations.reference import ReferenceExecutor

    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    sig, target = cal[299], cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    data = MarketData(store)
    ref_prices = {s: fnum(b["close"]) for s, b in data.stock_day(sig, ["000001", "000002"]).items()}
    targets = {"000001": 0.5, "000002": 0.5}
    equity = 1_000_000.0
    orders = ref_size_orders(targets=targets, positions={}, prices=ref_prices, equity=equity)
    assert [(o["symbol"], o["quantity"]) for o in orders] == [("000001", 59000), ("000002", 32900)]
    day_bars = data.stock_day(target, ["000001", "000002"])
    # pre-fix OMS froze per-order estimates and capped each order at available + own frozen
    freeze = {o["symbol"]: round(o["quantity"] * ref_prices[o["symbol"]] * 1.002 + 5.0, 2) for o in orders}
    total_est = sum(freeze.values())
    available = round(equity - total_est, 2)
    broker = PaperBroker(data, BrokerConfig())
    old_fills = []
    old_fees = {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "impact_cost": 0.0, "slippage_cost": 0.0, "total": 0.0}
    positions: dict[str, int] = {}
    spent = 0.0
    for o in sorted(orders, key=lambda x: x["symbol"]):
        ord_dict = {"order_id": "o_" + o["symbol"], "account_id": "P001", "symbol": o["symbol"], "side": o["side"], "remaining_quantity": o["quantity"]}
        rep, trade = broker.execute_order(
            ord_dict, trading_date=target, available_cash=available, frozen_remaining=freeze[o["symbol"]],
            position_available=0, position_total=0, today_buy_qty=0,
        )
        assert trade is not None
        needed = trade.notional + trade.commission + trade.transfer_fee + trade.impact_cost
        release = min(freeze[o["symbol"]], needed)
        available = round(available + release - (trade.notional + trade.commission + trade.transfer_fee), 2)
        positions[o["symbol"]] = positions.get(o["symbol"], 0) + trade.quantity
        spent += trade.notional + trade.commission + trade.transfer_fee
        old_fills.append({"symbol": trade.symbol, "side": trade.side, "quantity": trade.quantity, "price": round(trade.price, 4)})
        for k in old_fees:
            if k == "total":
                continue
            old_fees[k] = round(old_fees[k] + float(getattr(trade, k)), 2)
        old_fees["total"] = round(old_fees["total"] + trade.total_cost, 2)
    # pre-fix fills: 58,800 / 32,800; reference/current protocol: 59,000 / 32,700
    assert sorted((f["symbol"], f["quantity"]) for f in old_fills) == [("000001", 58800), ("000002", 32800)]
    ex = ReferenceExecutor(initial_capital=equity, slippage_bps=5.0)
    ref_res = ex.execute_day(target, orders, day_bars)
    ref_snap = ex.mark_to_market(target, day_bars)
    assert sorted((f["symbol"], f["quantity"]) for f in ref_res["fills"]) == [("000001", 59000), ("000002", 32700)]
    old_cash = round(equity - spent, 2)
    old_mv = round(sum(positions[s] * fnum(day_bars[s]["close"]) for s in positions), 2)
    old_nav = round((old_cash + old_mv) / equity, 6)
    base = {"L1_RAW_DATA": "same", "L5_TARGET_HOLDINGS": targets, "L6_REBALANCE_ORDERS": [{"symbol": o["symbol"], "side": o["side"], "quantity": o["quantity"]} for o in orders]}
    expected = {**base, "L7_FILLS": [{"symbol": f["symbol"], "side": f["side"], "quantity": f["quantity"], "price": round(float(f["price"]), 4)} for f in ref_res["fills"]],
                "L8_FEES": {k: round(v, 2) for k, v in ref_res["fees"].items()},
                "L9_CASH_POSITIONS": {"available_cash": round(ref_snap["cash"], 2), "frozen_cash": 0.0, "unsettled_cash": 0.0, "cash": round(ref_snap["cash"], 2), "positions": ref_snap["positions"]},
                "L10_NAV": {"nav": round(ref_snap["nav"], 6), "total_equity": round(ref_snap["total_equity"], 2)}}
    actual = {**base, "L7_FILLS": old_fills, "L8_FEES": old_fees,
              "L9_CASH_POSITIONS": {"available_cash": old_cash, "frozen_cash": 0.0, "unsettled_cash": 0.0, "cash": old_cash, "positions": positions},
              "L10_NAV": {"nav": old_nav, "total_equity": round(old_cash + old_mv, 2)}}
    res = compare_sides({target.isoformat(): expected}, {target.isoformat(): actual}, left_label="post_fix_reference", right_label="pre_fix_oms")
    assert res["overall_identical"] is False
    assert res["first_divergence_stage"] == "L7_FILLS"
    rec = res["per_day"][0]
    assert set(rec["affected_symbols"]) >= {"000001", "000002"}
    assert rec["levels"]["L8_FEES"]["equal"] is False
    assert rec["levels"]["L9_CASH_POSITIONS"]["equal"] is False
    assert rec["levels"]["L10_NAV"]["equal"] is False
    assert "L8_FEES" in rec["downstream_impact_summary"] and "L10_NAV" in rec["downstream_impact_summary"]


def test_independent_signal_builder_clean_room_levels() -> None:
    """Unit test for clean-room eligibility/factor/ranking/targets used in Experiment C."""
    n_days, n_syms = 270, 3
    cal = []
    d = dt.date(2024, 1, 1)
    while len(cal) < n_days:
        if d.weekday() < 5:
            cal.append(d)
        d += dt.timedelta(days=1)
    adj = np.full((n_days, n_syms), 10.0)
    for t in range(n_days):
        adj[t, 0] = 10.0 + 0.01 * t
        adj[t, 1] = 5.0 + 0.001 * t
        adj[t, 2] = 20.0 - 0.01 * t
    close = adj.copy()
    amount = np.full((n_days, n_syms), 1000.0)
    amount[:, 0] = 500.0 + np.arange(n_days)
    amount[:, 1] = 900.0 + np.arange(n_days)
    amount[:, 2] = 100.0 + np.arange(n_days)
    valid = np.ones((n_days, n_syms), dtype=bool)
    tradable = valid.copy()
    old_ord = (dt.date(2020, 1, 1)).toordinal()
    class P:
        pass
    p = P()
    p.symbols = ["000001", "000002", "600000"]
    p.calendar = cal
    p.n_days, p.n_syms = n_days, n_syms
    p.adj_close, p.close, p.amount, p.valid, p.tradable = adj, close, amount, valid, tradable
    p.list_date_ord = np.array([old_ord, old_ord, old_ord], dtype=np.int64)
    p.delist_date_ord = np.array([10**9, 10**9, 10**9], dtype=np.int64)
    p.st_legacy = np.zeros((n_days, n_syms), dtype=bool)
    p.st_known_legacy = np.ones(n_syms, dtype=bool)
    p.date_to_row = {x: i for i, x in enumerate(cal)}
    p.reference = {"float_shares_daily": None, "share_capital": None}
    p.date_row = lambda x: p.date_to_row.get(x)
    b = IndependentSignalBuilder(store=None, panel=p)
    sig = cal[-1]
    el = b.eligibility(sig)
    assert el["n_eligible"] == 3 and el["symbols"] == ["000001", "000002", "600000"]
    t = b.targets("low_amount_top30", sig)
    # ascending amount_mean_20: 600000 (lowest) then 000001 then 000002 -> equal weights 1/3
    assert t["ranking"] == ["600000", "000001", "000002"]
    assert all(abs(v - 1 / 3) < 1e-12 for v in t["weights"].values())
    # independent formula check: mean of last 20 amount values for 600000
    expected = float(np.mean(amount[-20:, 2]))
    assert abs(t["scores"]["600000"] - expected) < 1e-9
    r1 = b.targets("random_top30_seed20260101", sig)
    r2 = b.targets("random_top30_seed20260101", sig)
    assert r1["ranking"] == r2["ranking"] and len(r1["ranking"]) == 3


def test_cli_post_run_recovery_failure_falls_back_to_skip(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app
    from quantlab.paper import scheduler as sched_mod

    store, prov = seed_long_store(tmp_path)
    make_paper_env(store, effective_from=prov.dates[270], paper_path=Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    monkeypatch.setattr(sched_mod, "scheduler_should_run", lambda *a, **k: {"should_run": False, "action": "SKIP_ALREADY_COMPLETED", "reason": "same-day run already COMPLETED", "run_date": prov.dates[270].isoformat()})
    import quantlab.operations.automation as auto_mod

    def boom(*a, **k):
        raise RuntimeError("simulated recovery failure")

    monkeypatch.setattr(auto_mod, "recover_post_run", boom)
    runner = CliRunner()
    r = runner.invoke(app, ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir), "daily", "run", "--date", "auto", "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["action"] == "SKIP_ALREADY_COMPLETED" and "simulated recovery failure" in out["post_run_recovery_error"]


def test_readonly_uri_immutable_avoids_wal_sidecar_touch(tmp_path: Path) -> None:
    from quantlab.paper.account import AccountService
    from quantlab.paper.db import PaperStore, read_only_uri

    p = tmp_path / "paper.sqlite"
    ps = PaperStore(p)
    AccountService(ps).open_account(account_id="P001", strategy_id="x", strategy_version="1.0.0", initial_capital=1000, inception_date="2024-01-02")
    uri = read_only_uri(p)
    assert "immutable=1" in uri  # clean WAL absent/empty
    wal = Path(str(p) + "-wal")
    shm = Path(str(p) + "-shm")
    wal.write_bytes(b"")
    shm.write_bytes(b"")
    old = 1_700_000_000
    import os
    os.utime(wal, (old, old))
    os.utime(shm, (old, old))
    ro = PaperStore(p, read_only=True)
    assert ro.scalar("SELECT COUNT(*) FROM accounts") == 1
    assert int(wal.stat().st_mtime) == old and int(shm.stat().st_mtime) == old
