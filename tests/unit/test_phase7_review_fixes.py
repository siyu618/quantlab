"""Regression tests for independent Phase 7 review findings."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from quantlab.paper.account import AccountService
from quantlab.paper.db import PaperStore
from quantlab.paper.models import Trade
from quantlab.paper.pipeline import DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.replay import replay_dir
from quantlab.phase6 import hypotheses, residual_fixes
from tests.phase7_helpers import (
    freeze_simple_prediction,
    make_paper_env,
    make_services,
    seed_long_store,
)


def test_stress_sell_impact_not_double_deducted(tmp_path: Path) -> None:
    ps = PaperStore(tmp_path / "p.sqlite")
    svc = AccountService(ps)
    svc.open_account(account_id="P001", strategy_id="x", strategy_version="1.0.0", initial_capital=100000, inception_date="2024-01-02")
    svc.start_new_day("P001", "2024-01-02")
    # buy with impact embedded (notional uses execution price; impact informational)
    t1 = Trade("t1", "o1", "P001", "600000", "BUY", 1000, 10.0, 10000.0, 5.0, 0.0, 0.1, 5.0, 2.0, 7.1, "2024-01-02", "2024-01-02T09:30:00+08:00", "STRESS_EXECUTION")
    svc.record_trade(t1)
    svc.start_new_day("P001", "2024-01-03")
    # sell price already reflects adverse impact (9.98); impact_cost must remain informational only
    t2 = Trade("t2", "o2", "P001", "600000", "SELL", 1000, 9.98, 9980.0, 5.0, 4.99, 0.1, 5.0, 2.0, 12.09, "2024-01-03", "2024-01-03T09:30:00+08:00", "STRESS_EXECUTION")
    svc.record_trade(t2)
    r = svc.reconcile("P001", block_on_failure=False)
    assert r["ok"], r["errors"]


def test_oms_crash_after_trade_does_not_duplicate_fill(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start, target = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=start)
    svc, oms, data = make_services(store, ps)
    svc.start_new_day("P001", start.isoformat())
    svc.start_new_day("P001", target.isoformat())
    ref = {s: b["close"] for s, b in data.stock_day(start, ["000001", "000002"]).items()}
    res = oms.apply_targets(account_id="P001", targets={"000001": 0.5, "000002": 0.5}, signal_date=start, target_date=target, prediction_id="p1", reference_prices=ref)
    oms.execute_pending_orders(trading_date=target, account_id="P001")
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades")
    # simulate crash after record_trade committed but before order status update
    oid = res["orders"][0]["order_id"]
    with ps.transaction() as con:
        con.execute("UPDATE orders SET status='SUBMITTED', filled_quantity=0, remaining_quantity=requested_quantity, average_fill_price=NULL WHERE order_id=?", (oid,))
    out = oms.execute_order(oid, trading_date=target)
    assert out["status"] == "already_attempted_today_repaired"
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    assert svc.reconcile("P001")["ok"]
    # earlier date cannot execute future-dated order
    res2 = oms.execute_order(oid, trading_date=cal[269])
    assert res2["status"] in ("already_terminal", "not_due_yet")


def test_pipeline_late_prediction_not_traded_and_same_prediction_orders_kept(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start, target = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=start)
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=start, target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    # make frozen_at after target open -> late prediction must not trade in continuous account
    with ps.transaction() as con:
        con.execute("UPDATE paper_predictions SET frozen_at=? WHERE target_execution_date=?", ("2099-01-01T00:00:00Z", target.isoformat()))
    pipe = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False))
    res = pipe.run(run_date=target)
    out6 = json.loads(ps.fetchone("SELECT outputs_json FROM run_steps WHERE run_id=? AND step_no=6", (res["run_id"],))["outputs_json"])
    p001 = next(a for a in out6["accounts"] if a["account_id"] == "P001")
    assert p001["status"] == "LATE_PREDICTION_NOT_TRADED"
    assert ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'") == 0
    # restore valid frozen_at and test repeated step6 with same prediction does not cancel its own orders
    with ps.transaction() as con:
        con.execute("UPDATE paper_predictions SET frozen_at=? WHERE target_execution_date=?", (cal[269].isoformat() + "T16:00:00+08:00", target.isoformat()))
        con.execute("UPDATE run_steps SET status='PENDING' WHERE run_id=? AND step_no IN (6,7)", (res["run_id"],))
    res2 = pipe.run(run_date=target)
    n_orders = ps.scalar("SELECT COUNT(*) FROM orders WHERE account_id='P001'")
    assert n_orders > 0
    # simulate crash before last_target_hash update: rerun step6 with same prediction (reset step 6 to PENDING)
    with ps.transaction() as con:
        con.execute("UPDATE run_steps SET status='PENDING' WHERE run_id=? AND step_no=6", (res2["run_id"],))
        con.execute("UPDATE accounts SET last_target_hash=NULL, last_target_json=NULL WHERE account_id='P001'")
    res3 = pipe.run(run_date=target)
    out6b = json.loads(ps.fetchone("SELECT outputs_json FROM run_steps WHERE run_id=? AND step_no=6", (res3["run_id"],))["outputs_json"])
    p001b = next(a for a in out6b["accounts"] if a["account_id"] == "P001")
    assert p001b.get("cancelled_open_orders", 0) == 0
    assert ps.scalar("SELECT COUNT(*) FROM orders WHERE account_id='P001' AND status='CANCELLED'") == 0


def test_blocked_account_refuses_corporate_actions_and_marking(tmp_path: Path) -> None:
    ps = PaperStore(tmp_path / "p.sqlite")
    svc = AccountService(ps)
    svc.open_account(account_id="P001", strategy_id="x", strategy_version="1.0.0", initial_capital=100000, inception_date="2024-01-02")
    svc.start_new_day("P001", "2024-01-02")
    svc.record_trade(Trade("t1", "o1", "P001", "000001", "BUY", 1000, 10.0, 10000.0, 5.0, 0.0, 0.1, 0.0, 0.0, 5.1, "2024-01-02", "2024-01-02T09:30:00+08:00", "THEORETICAL_OPEN"))
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash='9999999.00', status='RECONCILIATION_BLOCKED' WHERE account_id='P001'")
    svc.start_new_day("P001", "2024-01-03")
    with pytest.raises(RuntimeError):
        svc.apply_dividend("P001", "000001", "2024-01-03", 0.5)
    with pytest.raises(RuntimeError):
        svc.apply_bonus("P001", "000001", "2024-01-03", 0.0, 0.1)
    with pytest.raises(RuntimeError):
        svc.settle_delisting("P001", "000001", "2024-01-03", 10.0)
    with pytest.raises(RuntimeError):
        svc.mark_to_market("P001", "2024-01-03", {"000001": {"price": 10.0, "valuation_status": "LIVE_PRICE"}})
    assert svc.settle_cash("P001", "2024-01-03").get("blocked") is True
    # cannot unblock while inconsistent; fix state then unblock
    assert svc.unblock_account("P001")["status"] == "REFUSED_STILL_INCONSISTENT"
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash='89994.90' WHERE account_id='P001'")
    assert svc.unblock_account("P001")["status"] == "ACTIVE"


def test_v3_real_clock_rerun_unconfirmed_and_label_guard(tmp_path: Path, monkeypatch) -> None:
    from quantlab.forward import observation as fwd
    from quantlab.forward.protocol_v3 import generate_forward_v3
    from tests.unit.test_phase7_forward_v2v3 import FlexibleProvider, _seed

    prov = FlexibleProvider()
    store = _seed(tmp_path, "v3clock", prov)
    fwd.register_strategies(store)
    cal = fwd._calendar(store)
    sig = cal[270]
    target = fwd._next_trading_day(cal, sig)
    open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=fwd.CST)
    r = generate_forward_v3(store, now=open_t - dt.timedelta(hours=2), signal_date=sig, strategy_ids=["low_amount_top30"], fault_inject="crash_after_commit")
    assert r["n_inconclusive"] == 1
    # rerun with a different real-clock time must NOT raise; stays unconfirmed
    r2 = generate_forward_v3(store, now=open_t - dt.timedelta(minutes=30), signal_date=sig, strategy_ids=["low_amount_top30"])
    assert r2["records"][0]["status"] == "already_unconfirmed_no_backfill"
    assert fwd.forward_status(store)["n_true_prospective"] == 0
    # replay label traversal rejected
    with pytest.raises(ValueError):
        replay_dir(store, "..")
    with pytest.raises(ValueError):
        replay_dir(store, "a/b")


def test_phase6_dynamic_plan_audit_and_hypothesis_dict_orientation(tmp_path: Path) -> None:
    import sqlite3

    art = tmp_path / "art"
    rdir = art / "research" / "phase4_1" / "study_ok"
    rdir.mkdir(parents=True)
    spec = {"apiVersion": "quantlab/v2", "metadata": {"id": "study_ok"}, "spec": {"x": 1}}
    plan = {"api_version": "quantlab/v2", "plan_version": "v1", "research_id": "study_ok", "spec_hash": "s", "data_version": "dv", "plan_hash": "H", "spec": spec, "nodes": [], "order": [], "parameter_bindings": {}, "experiment_plan": {"experiments": [], "periods": [], "type": "grid"}}
    (rdir / "plan.json").write_text(json.dumps(plan))
    db = art / "engine.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE research_versions (research_id TEXT, version INTEGER, spec_json TEXT, spec_hash TEXT, plan_hash TEXT, data_version TEXT)")
    con.execute("INSERT INTO research_versions VALUES (?,?,?,?,?,?)", ("study_ok", 1, json.dumps(spec), "s", "H", "dv"))
    con.commit()
    con.close()
    rep = residual_fixes.audit_illiquidity_plan_hash(art, db, research_id="study_ok")
    assert rep["hashes_match"] is True and rep["formal_conclusion_blocked"] is False
    assert rep["classification"]["unexplained_mismatch"] is False
    # dict-shaped factor_definitions orientation conflict is detected
    h = {
        "title": "T", "research_gap_ids": ["g"], "question": "Q?", "economic_rationale": "r", "hypothesis": "H",
        "null_hypothesis": "H0", "alternative_explanations": [], "expected_direction": "POSITIVE",
        "factor_definitions": {"f": {"expr": "x", "direction": "lower_is_better"}},
        "required_controls": ["size"], "required_data": ["stock_bars"], "predicted_behavior": "positive",
        "falsification_conditions": ["x"], "primary_metric": "analytics.f.ic.rank_ic.hac_t",
        "secondary_metrics": [], "acceptance_criteria": [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": ">=", "value": 2.0}],
        "rejection_criteria": [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": "<", "value": 2.0}],
        "statistical_method": "HAC", "multiple_testing_family": "f", "experiment_budget": {"max_experiments": 1},
        "compute_budget": {"minutes": 1}, "novelty": "low", "similarity_to_existing": [], "dependencies": [],
        "status": "DRAFT", "parent_hypothesis": None, "source": "AGENT_PROPOSED",
    }
    v = hypotheses.validate_hypothesis(h)
    assert not v["valid"] and any("factor orientation conflict" in e for e in v["errors"])
    h2 = json.loads(json.dumps(h))
    h2["factor_definitions"] = [{"name": "f", "expr": "x"}]
    h2["primary_metric"] = "find best metric"
    v2 = hypotheses.validate_hypothesis(h2)
    assert not v2["valid"] and any("primary_metric path invalid" in e for e in v2["errors"])
