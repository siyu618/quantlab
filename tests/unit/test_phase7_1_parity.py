"""Phase 7.1 Execution Parity Framework tests: L1..L10, reference cross-checks, CLI (synthetic TEST DATA)."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path

from quantlab.execution.rules import board_of, lot_rule_for
from quantlab.operations.parity import (
    PARITY_TOLERANCES,
    STAGES,
    analyze_phase7_60d_gap,
    compare_level,
    compare_sides,
    construct_targets_reference,
    construct_targets_shared,
    experiment_a,
    experiment_b,
    explain_parity,
    paper_levels,
    reference_levels_from_paper,
    write_parity_report,
)
from quantlab.operations.reference import (
    ReferenceExecutor,
    ref_align_buy,
    ref_align_sell,
    ref_fees,
    ref_lot_rule,
)
from quantlab.paper.account import AccountService
from quantlab.paper.broker import BrokerConfig, PaperBroker
from quantlab.paper.data import MarketData
from quantlab.paper.pipeline import DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.util import D, fnum
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store


def _run_paper(store, ps, target, signal_date, targets, *, sid="low_amount_top30"):
    freeze_simple_prediction(ps, strategy_id=sid, signal_date=signal_date, target_date=target, targets=targets, mode="FORWARD_PAPER")
    pipe = DailyPipeline(
        store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps),
        config=PipelineConfig(compute_signals=False, allow_before_close=True),
    )
    return pipe.run(run_date=target)


def test_reference_fee_lot_and_sizing_parity() -> None:
    broker = PaperBroker(data=None, config=BrokerConfig(model="THEORETICAL_OPEN", slippage_bps=5.0))  # type: ignore[arg-type]
    for day in (dt.date(2022, 3, 1), dt.date(2022, 5, 5), dt.date(2023, 8, 27), dt.date(2024, 1, 2), dt.date(2024, 7, 1)):
        for side in ("BUY", "SELL"):
            for qty in (100, 150, 1000, 12300, 20000):
                for px in (3.37, 12.3456, 88.88):
                    pf = broker._fees(day, side, px, qty)
                    rf = ref_fees(day, side, px, qty, commission_rate=0.0003, min_commission=5.0, slippage_bps=5.0)
                    assert fnum(pf["exec_price"]) == float(rf["exec_price"])
                    for k in ("notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "total_fees"):
                        assert float(pf[k]) == float(rf[k]), (day, side, qty, px, k, pf[k], rf[k])
    # lot rules: ref vs shared for main, ChiNext, STAR, BSE
    for sym in ("000001", "300001", "688001", "920001"):
        shared = lot_rule_for(board_of(sym))
        mn, step, sell_step, odd_only = ref_lot_rule(sym)
        assert (shared.min_qty, shared.step, shared.sell_step, shared.sell_odd_lot_closing_only) == (mn, step, sell_step, odd_only)
        for q in (0, 50, 99, 100, 150, 250, 1000):
            assert shared.align_buy(q) == ref_align_buy(q, sym)
            assert shared.align_sell_reduce(q) == ref_align_sell(q, sym, closing_all=False)


def test_reference_accounting_trade_dividend_bonus_delisting_parity(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    ps, _, _ = make_paper_env(store, effective_from=prov.dates[0])
    svc = AccountService(ps, data_version="dv_synthetic_test")
    data = MarketData(store)
    day = prov.dates[300]
    # 1) fill parity: broker vs reference executor
    order = {"order_id": "o1", "account_id": "P001", "symbol": "000001", "side": "BUY", "remaining_quantity": 1000}
    broker = PaperBroker(data, BrokerConfig())
    rep, trade = broker.execute_order(order, trading_date=day, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert trade is not None
    bars = data.stock_day(day)
    ex = ReferenceExecutor(initial_capital=1_000_000.0)
    res = ex.execute_day(day, [{"symbol": "000001", "side": "BUY", "quantity": 1000}], bars)
    fill = res["fills"][0]
    assert fill["quantity"] == trade.quantity
    assert round(fill["price"], 4) == round(trade.price, 4)
    for attr in ("commission", "stamp_duty", "transfer_fee", "slippage_cost", "impact_cost"):
        assert round(fill[attr], 2) == round(float(getattr(trade, attr)), 2)
    # apply to paper account + reference and compare cash/positions/nav
    svc.start_new_day("P001", day)
    svc.record_trade(trade)
    snap = ex.mark_to_market(day, bars)
    acc = svc.get_account("P001")
    assert int(svc.positions("P001")[0]["total_quantity"]) == 1000 == snap["positions"]["000001"]
    assert float(D(acc["available_cash"]) + D(acc["frozen_cash"]) + D(acc["unsettled_cash"])) == round(snap["cash"], 2)
    # mark paper to market at close and compare NAV
    m = svc.mark_to_market("P001", day, {"000001": {"price": fnum(bars["000001"]["close"]), "valuation_status": "LIVE_PRICE", "stale_days": 0, "price_as_of": day.isoformat(), "suspension_status": "TRADING", "delisting_status": "LISTED"}})
    assert abs(fnum(m["nav"]) - snap["nav"]) <= PARITY_TOLERANCES["nav"]
    assert abs(fnum(m["total_equity"]) - snap["total_equity"]) <= PARITY_TOLERANCES["equity_cny"]
    # 2) dividend and bonus parity
    div_day = dt.date(2024, 5, 6)
    svc.apply_dividend("P001", "000001", div_day, 0.5)
    ex.apply_dividends(div_day, [{"symbol": "000001", "cash_dividend_per_share": 0.5, "bonus_shares_per_share": 0.2, "transfer_shares_per_share": 0.1}])
    svc.apply_bonus("P001", "000001", div_day, 0.2, 0.1)
    acc = svc.get_account("P001")
    paper_cash = float(D(acc["available_cash"]) + D(acc["frozen_cash"]) + D(acc["unsettled_cash"]))
    assert paper_cash == round(float(ex.cash), 2)
    assert int(svc.positions("P001")[0]["total_quantity"]) == ex.positions["000001"] == 1000 + 300
    # 3) delisting settlement parity (haircut 0)
    delist_day = dt.date(2024, 6, 3)
    lp = fnum(bars["000001"]["close"])
    ex.last_valid_price["000001"] = lp
    ev = svc.settle_delisting("P001", "000001", delist_day, lp, haircut=0.0)
    assert ev is not None
    ex.settle_delistings(delist_day, {"000001"})
    acc = svc.get_account("P001")
    paper_cash = float(D(acc["available_cash"]) + D(acc["frozen_cash"]) + D(acc["unsettled_cash"]))
    assert paper_cash == round(float(ex.cash), 2)
    assert "000001" not in ex.positions
    assert svc.reconcile("P001")["ok"]


def test_parity_l1_l10_identical_fixed_signals_and_fields(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    r = _run_paper(store, ps, target, cal[299], {"000001": 0.5, "000002": 0.5})
    assert r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    data = MarketData(store)
    res = experiment_a(ps, "P001", data)
    assert res["overall_identical"] is True, res["first_divergence"]
    assert res["dates_compared"] >= 1
    assert res["first_divergence_date"] is None and res["first_divergence_stage"] is None
    assert set(res["levels"]) == set(STAGES)
    assert res["tolerances"]["fees_cny"] == 0.005 and res["tolerances"]["nav"] == 1e-6
    # explicit per-level checks: fees to cent, holdings exact, NAV within tolerance
    act = paper_levels(ps, "P001", data=data)[target.isoformat()]
    ref = reference_levels_from_paper(ps, "P001", data)[target.isoformat()]
    for k in ("commission", "stamp_duty", "transfer_fee", "total"):
        assert round(act["L8_FEES"][k], 2) == round(ref["L8_FEES"][k], 2)
    assert act["L9_CASH_POSITIONS"]["positions"] == ref["L9_CASH_POSITIONS"]["positions"]
    assert abs(act["L10_NAV"]["nav"] - ref["L10_NAV"]["nav"]) <= 1e-6
    assert abs(act["L9_CASH_POSITIONS"]["cash"] - ref["L9_CASH_POSITIONS"]["cash"]) <= 0.005


def test_parity_stage_detection_root_cause_and_tolerances(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _run_paper(store, ps, target, cal[299], {"000001": 0.5, "000002": 0.5})
    data = MarketData(store)
    base = paper_levels(ps, "P001", data=data)
    day = target.isoformat()
    # identical comparison
    same = compare_sides(base, copy.deepcopy(base))
    assert same["overall_identical"] is True
    # mutate each stage in turn -> first divergence is that stage, downstream impact lists later stages
    cases = [
        ("L1_RAW_DATA", lambda lv: lv.__setitem__("L1_RAW_DATA", {"stock_bar_count": 999, "stock_close_hash": "x", "index_symbols": []})),
        ("L2_UNIVERSE", lambda lv: lv.__setitem__("L2_UNIVERSE", ["000001", "000002"])),
        ("L3_FACTOR_VALUES", lambda lv: lv.__setitem__("L3_FACTOR_VALUES", {"000001": 0.1, "000002": 0.2})),
        ("L4_SIGNAL_RANKING", lambda lv: lv.__setitem__("L4_SIGNAL_RANKING", ["000001"])),
        ("L5_TARGET_HOLDINGS", lambda lv: lv.__setitem__("L5_TARGET_HOLDINGS", {"000001": 0.4, "000002": 0.6})),
        ("L6_REBALANCE_ORDERS", lambda lv: lv.__setitem__("L6_REBALANCE_ORDERS", [{"symbol": "000001", "side": "BUY", "quantity": 100}])),
        ("L7_FILLS", lambda lv: lv.__setitem__("L7_FILLS", [{"symbol": "000001", "side": "BUY", "quantity": 100, "price": 1.0}])),
        ("L8_FEES", lambda lv: lv.__setitem__("L8_FEES", {**lv["L8_FEES"], "commission": lv["L8_FEES"]["commission"] + 1.0})),
        ("L9_CASH_POSITIONS", lambda lv: lv.__setitem__("L9_CASH_POSITIONS", {**lv["L9_CASH_POSITIONS"], "cash": lv["L9_CASH_POSITIONS"]["cash"] + 1.0})),
        ("L10_NAV", lambda lv: lv.__setitem__("L10_NAV", {"nav": lv["L10_NAV"]["nav"] + 0.001, "total_equity": lv["L10_NAV"]["total_equity"] + 1000})),
    ]
    for stage, mutate in cases:
        alt = copy.deepcopy(base)
        mutate(alt[day])
        res = compare_sides(alt, base, left_label="expected", right_label="actual")
        assert res["overall_identical"] is False, stage
        assert res["first_divergence_date"] == day
        assert res["first_divergence_stage"] == stage, (stage, res["first_divergence_stage"])
        rec = res["per_day"][0]
        for field in ("first_divergence_date", "first_divergence_stage", "affected_symbols", "expected_value", "actual_value", "abs_difference", "relative_difference", "root_cause", "downstream_impact_summary"):
            assert field in rec, field
        assert rec["root_cause_detail"]["category"] in ("DATA_SOURCE_DIFF", "UNIVERSE_DEFINITION_DIFF", "FACTOR_DEFINITION_DIFF", "RANKING_TIEBREAK_DIFF", "PORTFOLIO_CONSTRUCTION_DIFF", "ORDER_SIZING_DIFF", "FILL_MODEL_DIFF", "FEE_MODEL_DIFF", "ACCOUNTING_DIFF", "NAV_VALUATION_DIFF")
        ex = explain_parity(res)
        assert ex["first_divergence_stage"] == stage and ex["rows"]
    # fee tolerance to cent: 0.004 equal, 0.006 divergent
    base_fee = {"commission": 5.0, "stamp_duty": 1.0, "transfer_fee": 0.1, "impact_cost": 0.0, "total": 6.1}
    assert compare_level("L8_FEES", base_fee, {**base_fee, "commission": 5.004})["equal"] is True
    assert compare_level("L8_FEES", base_fee, {**base_fee, "commission": 5.006})["equal"] is False
    # NAV tolerance
    nv = {"nav": 1.0, "total_equity": 1_000_000.0}
    assert compare_level("L10_NAV", nv, {"nav": 1.0 + 5e-7, "total_equity": 1_000_000.0})["equal"] is True
    assert compare_level("L10_NAV", nv, {"nav": 1.0 + 2e-6, "total_equity": 1_000_000.0})["equal"] is False
    # missing date coverage divergence
    res_missing = compare_sides({}, base)
    assert res_missing["first_divergence_date"] == day and res_missing["first_divergence_stage"] == "L1_RAW_DATA"
    assert res_missing["missing_dates_left"] == [day]


def test_parity_tight_cash_before_after_fix_note(tmp_path: Path) -> None:
    """Cash-tight equal-weight target now achieves exact L1..L10 parity after the OMS cash-reservation/ordering fix."""
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _run_paper(store, ps, target, cal[299], {"000001": 0.5, "000002": 0.5})
    res = experiment_a(ps, "P001", MarketData(store))
    assert res["overall_identical"] is True, res["first_divergence"]


def test_experiment_b_independent_portfolio_construction() -> None:
    days = {
        "2026-01-05": {"universe": ["A", "B", "C", "D"], "factor_values": {"A": 0.4, "B": 0.4, "C": 0.2, "D": 0.1}},
        "2026-01-06": {"universe": ["A", "B", "C", "D"], "factor_values": {"A": 0.1, "B": 0.3, "C": 0.6, "D": 0.9}},
    }
    res = experiment_b(days, top_n=2, weight_mode="equal")
    assert res["overall_identical"] is True, res["first_divergence"]
    # fixed targets direct equality
    assert construct_targets_shared(days["2026-01-05"]["factor_values"], days["2026-01-05"]["universe"], 2) == construct_targets_reference(days["2026-01-05"]["factor_values"], days["2026-01-05"]["universe"], 2)
    # inject a construction divergence -> L5 (and L4 if ordering differs)
    alt_left = {"2026-01-05": {"L1_RAW_DATA": {}, "L2_UNIVERSE": ["A", "B", "C", "D"], "L3_FACTOR_VALUES": {"A": 0.4}, "L4_SIGNAL_RANKING": ["A", "B"], "L5_TARGET_HOLDINGS": {"A": 0.5, "B": 0.5}}}
    alt_right = {"2026-01-05": {"L1_RAW_DATA": {}, "L2_UNIVERSE": ["A", "B", "C", "D"], "L4_SIGNAL_RANKING": ["A", "B"], "L3_FACTOR_VALUES": {"A": 0.4}, "L5_TARGET_HOLDINGS": {"A": 0.6, "B": 0.4}}}
    res2 = compare_sides(alt_left, alt_right)
    assert res2["first_divergence_stage"] == "L5_TARGET_HOLDINGS"


def test_phase7_gap_analysis_readonly_and_report(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _run_paper(store, ps, target, cal[299], {"000001": 0.5, "000002": 0.5})
    h_before = hashlib.sha256(ps.path.read_bytes()).hexdigest()
    comp = tmp_path / "comparison.json"
    comp.write_text(json.dumps({"differences": ["factor/window-mode boundary selection", "order sizing/sequence + partial/carry rules", "Decimal cent rounding"]}))
    gap = analyze_phase7_60d_gap(ps.path, account_id="P001", comparison_json=comp)
    assert gap["paper_metrics"]["n_trades"] > 0
    stages = {c["first_affected_stage"] for c in gap["documented_root_causes"]}
    assert "L3_FACTOR_VALUES" in stages and "L6_REBALANCE_ORDERS" in stages and "L8_FEES" in stages
    h_after = hashlib.sha256(ps.path.read_bytes()).hexdigest()
    assert h_before == h_after  # read-only
    data = MarketData(store)
    res = experiment_a(ps, "P001", data)
    out = write_parity_report(res, tmp_path / "parity_out")
    assert Path(out["json"]).exists() and Path(out["markdown"]).exists()
    md = Path(out["markdown"]).read_text()
    assert "Execution Parity Report" in md and "L1_RAW_DATA" in md


def test_parity_cli_commands(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _run_paper(store, ps, target, cal[299], {"000001": 0.5, "000002": 0.5})
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    runner = CliRunner()
    out_json = tmp_path / "parity.json"
    left_json = tmp_path / "levels_left.json"
    right_json = tmp_path / "levels_right.json"
    r = runner.invoke(app, [*args, "parity", "run", "--experiment", "A", "--paper-db", str(ps.path), "--account", "P001", "--output", str(out_json), "--save-levels", str(left_json), "--json"])
    assert r.exit_code == 0, r.output
    summary = json.loads(r.output)
    assert summary["overall_identical"] is True
    assert out_json.exists() and left_json.exists()
    # compare left to itself (identical) and to a mutated copy (divergent at L8)
    lv = json.loads(left_json.read_text())
    day = next(iter(lv))
    lv[day]["L8_FEES"]["commission"] = lv[day]["L8_FEES"]["commission"] + 1.0
    right_json.write_text(json.dumps(lv))
    rc = runner.invoke(app, [*args, "parity", "compare", "--left", str(left_json), "--right", str(right_json), "--json"])
    assert rc.exit_code == 0, rc.output
    assert json.loads(rc.output)["first_divergence_stage"] == "L8_FEES"
    re_ = runner.invoke(app, [*args, "parity", "explain", "--result", str(out_json), "--json"])
    assert re_.exit_code == 0, re_.output
    assert json.loads(re_.output)["overall_identical"] is True
    rp = runner.invoke(app, [*args, "parity", "report", "--result", str(out_json), "--out-dir", str(tmp_path / "parity_dir"), "--json"])
    assert rp.exit_code == 0, rp.output
    assert Path(json.loads(rp.output)["markdown"]).exists()
    # experiment B via CLI
    inp = tmp_path / "b_input.json"
    inp.write_text(json.dumps({"2026-01-05": {"universe": ["A", "B"], "factor_values": {"A": 0.5, "B": 0.4}}}))
    rb = runner.invoke(app, [*args, "parity", "run", "--experiment", "B", "--input", str(inp), "--top-n", "2", "--json"])
    assert rb.exit_code == 0, rb.output
    assert json.loads(rb.output)["overall_identical"] is True
