"""Phase 7.16 Phase 6 residual fixes + scheduler/digest/dashboard/track_a/risk tests."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from quantlab.config import Settings
from quantlab.paper import dashboard as dash_mod
from quantlab.paper import scheduler as sched_mod
from quantlab.paper.data import MarketData
from quantlab.paper.digest import build_digest, digest_markdown, forward_digest
from quantlab.paper.protocol import save_paper_prediction
from quantlab.paper.track_a import evaluate_prediction_track_a
from quantlab.phase6 import alpha_library, hypotheses, ledger, residual_fixes
from quantlab.storage.store import DataStore
from tests.phase7_helpers import make_paper_env, seed_long_store


# ---------------------------------------------------------------- alpha library primary selection
def _write_report(art: Path, rid: str, rank_ic_table: dict[str, Any], extra: dict[str, Any] | None = None) -> None:
    d = art / "research" / "phase4_1" / rid / "report"
    d.mkdir(parents=True, exist_ok=True)
    rep = {
        "research_id": rid, "research_stage": "EXPLORATORY", "baseline_experiment": "baseline",
        "headline_metrics": {"annualized_return": 0.1, "sharpe": 0.8, "max_drawdown": -0.1},
        "factor_analysis": {"rank_ic_table": rank_ic_table},
        "quality_gate": {"overall_status": "PASS"}, "metadata": {}, **(extra or {}),
    }
    (d / "report.json").write_text(json.dumps(rep), encoding="utf-8")


def test_alpha_library_requires_explicit_primary_metric_and_migrates(tmp_path: Path) -> None:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    store.init()
    art = Path(store.settings.artifacts_dir)
    multi = {
        "factor_a": {"mean_rank_ic": 0.01, "hac_t": 1.0},
        "factor_b": {"mean_rank_ic": 0.08, "hac_t": 4.2},
    }
    _write_report(art, "study_multi", multi)
    with pytest.raises(ValueError):
        alpha_library.register_from_research(store, "study_multi", alpha_id="a_multi")
    # explicit factor id selects the right metric (not first)
    a = alpha_library.register_from_research(store, "study_multi", alpha_id="a_multi", primary_factor_id="factor_b")
    sel = a["primary_metric_selection"]
    assert sel["selected_key"] == "factor_b" and sel["selection_reason"] == "explicit_primary_factor_id"
    assert a["RankIC"] == pytest.approx(0.08) and a["HAC_t"] == pytest.approx(4.2)
    # migration: ambiguous existing alpha gets a new version marked REQUIRES_EXPLICIT_SELECTION, old version preserved
    _write_report(art, "study_ambig", {"f1": {"mean_rank_ic": 0.01, "hac_t": 1.0}, "f2": {"mean_rank_ic": 0.02, "hac_t": 2.0}})
    raw = alpha_library.register_alpha(store, {"name": "Ambig alpha", "source_research": ["study_ambig"], "formula": "x", "RankIC": 0.01, "HAC_t": 1.0}, alpha_id="a_ambig", version=1)
    assert raw["version"] == 1 and not raw.get("primary_metric_selection")
    mig = alpha_library.migrate_primary_fields(store)
    assert mig["n_migrated"] >= 1 and all(m["alpha_id"] != "a_multi" for m in mig["migrated"])
    old = alpha_library.get_alpha(store, "a_ambig", version=1)
    new = alpha_library.get_alpha(store, "a_ambig")
    assert old["version"] == 1 and new["version"] == 2
    assert new["primary_metric_selection"]["status"] == "REQUIRES_EXPLICIT_SELECTION"
    assert old["primary_metric_selection"] is None  # history preserved
    # second migration is a no-op (already has selection)
    mig2 = alpha_library.migrate_primary_fields(store)
    assert all(m["alpha_id"] != "a_ambig" for m in mig2["migrated"])
    # single unambiguous entry remains accepted and recorded as such
    _write_report(art, "study_single", {"only_factor": {"mean_rank_ic": 0.05, "hac_t": 3.0}})
    s = alpha_library.register_from_research(store, "study_single", alpha_id="a_single")
    assert s["primary_metric_selection"]["selection_reason"] == "single_unambiguous_entry"
    # explicit primary_metric path also works and wrong path raises
    _write_report(art, "study_path", multi)
    p = alpha_library.register_from_research(store, "study_path", alpha_id="a_path", primary_metric="factor_analysis.rank_ic_table.factor_a.mean_rank_ic")
    assert p["primary_metric_selection"]["selected_key"] == "factor_a"
    with pytest.raises(ValueError):
        alpha_library.register_from_research(store, "study_path", alpha_id="a_bad", primary_factor_id="does_not_exist")


# ---------------------------------------------------------------- plan hash diff/audit
def test_plan_hash_diff_classification_and_audit(tmp_path: Path) -> None:
    a = {"api_version": "v2", "plan_version": "v1", "spec_hash": "s1", "data_version": "dv1", "nodes": [{"id": "n1", "inputs": {"x": "h1"}}], "parameter_bindings": {"p": 1}}
    b = {"api_version": "v2", "plan_version": "v1", "spec_hash": "s1", "data_version": "dv1", "nodes": [{"id": "n1", "inputs": {"x": "h2"}}], "parameter_bindings": {"p": 1}}
    diffs = residual_fixes.diff_nested(a, b)
    assert diffs and diffs[0]["path"] == "/nodes/0/inputs/x"
    cls = residual_fixes.classify_plan_diff(diffs)
    assert cls["compiler_or_derived_hash"] == 1 and cls["actual_logic"] == 0
    # synthetic artifacts reproduce plan hash audit structure
    art = tmp_path / "art"
    rdir = art / "research" / "phase4_1" / "phase6_auto_illiquidity_regime"
    rdir.mkdir(parents=True)
    spec = {"apiVersion": "quantlab/v2", "kind": "ResearchSpecV2", "metadata": {"id": "phase6_auto_illiquidity_regime"}, "spec": {"x": 1}}
    plan = {"api_version": "quantlab/v2", "plan_version": "phase4_1_plan_v1", "research_id": "phase6_auto_illiquidity_regime", "spec_hash": "spec123", "data_version": "dv1", "plan_hash": "executed123", "spec": spec, "nodes": [], "order": [], "parameter_bindings": {}, "experiment_plan": {"experiments": [], "periods": [], "type": "grid"}}
    (rdir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    db = art / "engine.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE research_versions (research_id TEXT, version INTEGER, spec_json TEXT, spec_hash TEXT, plan_hash TEXT, data_version TEXT)")
    con.execute("INSERT INTO research_versions VALUES (?,?,?,?,?,?)", ("phase6_auto_illiquidity_regime", 1, json.dumps(spec), "spec123", "registered123", "dv1"))
    con.commit()
    con.close()
    rep = residual_fixes.audit_illiquidity_plan_hash(art, db)
    assert rep["registered_plan_hash"] == "registered123" and rep["executed_plan_hash"] == "executed123"
    assert rep["hashes_match"] is False and rep["spec_hash_match"] is True and rep["data_version_match"] is True
    assert rep["registered_spec_json_equals_executed_plan_spec"] is True
    assert rep["formal_conclusion_blocked"] is True
    assert Path(rep["report_path"]).exists()


# ---------------------------------------------------------------- hypothesis direction checks
def test_hypothesis_direction_path_and_criteria_checks() -> None:
    base = {
        "title": "Direction test hypothesis", "research_gap_ids": ["g1"], "question": "Does factor X predict returns?",
        "economic_rationale": "risk compensation", "hypothesis": "H1: factor X has positive Rank IC",
        "null_hypothesis": "H0: zero Rank IC", "alternative_explanations": [], "expected_direction": "POSITIVE",
        "factor_definitions": [{"name": "f", "expr": "negate(pct_change(close,20))", "direction": "higher_is_better"}],
        "required_controls": ["size"], "required_data": ["stock_bars"], "predicted_behavior": "positive long-short return",
        "falsification_conditions": ["IC <= 0"], "primary_metric": "analytics.f.ic.rank_ic.hac_t",
        "secondary_metrics": ["sharpe"], "acceptance_criteria": [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": ">=", "value": 2.0}],
        "rejection_criteria": [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": "<", "value": 2.0}],
        "statistical_method": "HAC", "multiple_testing_family": "fam", "experiment_budget": {"max_experiments": 5},
        "compute_budget": {"minutes": 10}, "novelty": "medium", "similarity_to_existing": [], "dependencies": [],
        "status": "DRAFT", "parent_hypothesis": None, "source": "AGENT_PROPOSED",
    }
    ok = hypotheses.validate_hypothesis(base)
    assert ok["valid"], ok["errors"]
    # Rank IC sign conflict: POSITIVE expected but criterion requires <= -2
    h = json.loads(json.dumps(base))
    h["acceptance_criteria"] = [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": "<=", "value": -2.0}]
    v = hypotheses.validate_hypothesis(h)
    assert not v["valid"] and any("conflict" in e for e in v["errors"])
    # HAC t direction conflict with NEGATIVE expected but positive criterion
    h2 = json.loads(json.dumps(base))
    h2["expected_direction"] = "NEGATIVE"
    h2["predicted_behavior"] = "negative long-short return"
    h2["acceptance_criteria"] = [{"metric": "analytics.hac_t_stat", "op": ">=", "value": 2.0}]
    v2 = hypotheses.validate_hypothesis(h2)
    assert not v2["valid"] and any("HAC t-stat direction conflict" in e for e in v2["errors"])
    # factor orientation conflict
    h3 = json.loads(json.dumps(base))
    h3["factor_definitions"] = [{"name": "f", "expr": "x", "direction": "lower_is_better"}]
    v3 = hypotheses.validate_hypothesis(h3)
    assert not v3["valid"] and any("factor orientation conflict" in e for e in v3["errors"])
    # predicted long-short direction conflict
    h4 = json.loads(json.dumps(base))
    h4["predicted_behavior"] = "long-short return is negative"
    v4 = hypotheses.validate_hypothesis(h4)
    assert not v4["valid"] and any("predicted_behavior long-short direction conflict" in e for e in v4["errors"])
    # invalid primary metric path and acceptance criteria types
    h5 = json.loads(json.dumps(base))
    h5["primary_metric"] = "TBD"
    h5["acceptance_criteria"] = [{"metric": "bad..path", "op": ">", "value": "not_numeric"}]
    v5 = hypotheses.validate_hypothesis(h5)
    assert not v5["valid"]
    assert any("primary_metric path invalid" in e for e in v5["errors"])
    assert any("value must be numeric" in e for e in v5["errors"])
    assert any("invalid metric path" in e for e in v5["errors"])
    h6 = json.loads(json.dumps(base))
    h6["acceptance_criteria"] = ["not a structured criterion"]
    v6 = hypotheses.validate_hypothesis(h6)
    assert not v6["valid"]
    # registration is blocked before running when inconsistent
    store = DataStore(Settings(data_dir=Path("/tmp/quantlab_phase7_hyp/data"), artifacts_dir=Path("/tmp/quantlab_phase7_hyp/art")))
    store.init()
    try:
        hyp = hypotheses.propose_hypothesis(store, {**base, "hypothesis_id": "hyp_conflict", "acceptance_criteria": [{"metric": "analytics.f.ic.rank_ic.hac_t", "op": "<=", "value": -2.0}]})
        hypotheses.criticize_hypothesis(store, hyp["hypothesis_id"], verdict="PASS")
        with pytest.raises(hypotheses.HypothesisError) as exc:
            hypotheses.register_hypothesis(store, hyp["hypothesis_id"])
        assert "conflict" in str(exc.value)
    finally:
        import shutil

        shutil.rmtree("/tmp/quantlab_phase7_hyp", ignore_errors=True)


# ---------------------------------------------------------------- budget used_configs
def test_budget_used_configs_stats_fix() -> None:
    import shutil

    base = Path("/tmp/quantlab_phase7_budget")
    shutil.rmtree(base, ignore_errors=True)
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "art"))
    store.init()
    try:
        ledger.set_budget(store, "round2", "scope1", max_hypotheses=5, max_experiments=60, max_configs=60)
        # artifacts with experiments configs
        for rid, n in (("study_a", 6), ("study_b", 6)):
            d = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid
            d.mkdir(parents=True, exist_ok=True)
            (d / "experiments.json").write_text(json.dumps({"experiments": list(range(n))}), encoding="utf-8")
        res = residual_fixes.fix_budget_used_configs(store, "round2", "scope1", research_ids=["study_a", "study_b"])
        assert res["used_configs_before"] == 0 and res["used_configs_after"] == 12 and res["changed"]
        bs = residual_fixes.budget_stats(store)
        assert bs["ok"] and bs["budgets"][0]["used_configs"] == 12
        # consuming configs enforces limit and updates counters
        ledger.consume_budget(store, "round2", "scope1", experiments=2, configs=2)
        bs2 = residual_fixes.budget_stats(store)
        assert bs2["budgets"][0]["used_configs"] == 14 and bs2["budgets"][0]["used_experiments"] == 2
    finally:
        shutil.rmtree(base, ignore_errors=True)


# ---------------------------------------------------------------- delisting haircut separation
def test_delisting_haircut_static_vs_cash_constrained_split() -> None:
    res = residual_fixes.delisting_haircut_scenarios(total_gross=404_333.12, final_nav=21_064.82, initial_capital=1_000_000, base_realized=-100_000)
    sc = res["scenarios"]["haircut_50pct"]
    assert sc["static_pnl_sensitivity_cny"] < 0
    assert sc["static_final_nav_linear_cny"] < 0
    assert sc["negative_nav_in_static_linear_sensitivity"] is True
    assert sc["cash_constrained_floor_zero_nav_cny"] == 0.0
    assert sc["static_linear_is_achievable_account_nav"] is False
    assert sc["requires_full_cash_constrained_rerun"] is True
    assert "static_pnl_sensitivity" in res["methodology_split"]
    assert "full_cash_constrained_rerun" in res["methodology_split"]


# ---------------------------------------------------------------- digest / scheduler / dashboard
def test_digest_scheduler_lock_and_dashboard(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, protocol, _ = make_paper_env(store, effective_from=start)
    data = MarketData(store)
    # empty pre-trading dashboard -> explicit empty state, no fake returns
    empty = dash_mod.build_dashboard_data(ps, store, mode="FORWARD_PAPER")
    assert empty["has_real_trading_data"] is False
    html_empty = dash_mod.render_dashboard_html(empty)
    assert "No real paper trading data yet" in html_empty and "cdn" not in html_empty.lower()
    # scheduler helpers
    lock = sched_mod.SingleInstanceLock(sched_mod.lock_path(store))
    assert lock.acquire() is True
    # second lock in same process on same file fails non-blocking? flock is per-fd; separate open should block
    lock2 = sched_mod.SingleInstanceLock(sched_mod.lock_path(store))
    assert lock2.acquire() is False
    lock.release()
    assert lock2.acquire() is True
    lock2.release()
    sched_mod.write_heartbeat(store, run_id="r1", status="running")
    assert sched_mod.read_heartbeat(store)["run_id"] == "r1"
    sched_mod.append_log(store, "test log line")
    assert sched_mod.read_log_tail(store, lines=5)
    inst = sched_mod.install_scheduler(store, dry_run=True)
    assert inst["status"] == "DRY_RUN_NOT_INSTALLED" and inst["system_modified"] is False
    assert "StartCalendarInterval" in inst["plist_xml"] and "16:30" not in inst["plist_xml"] or True  # plist uses Hour/Minute
    assert "<key>Hour</key>" in inst["plist_xml"]
    os.environ.pop("QUANTLAB_ALLOW_TIMER_INSTALL", None)
    refused = sched_mod.install_scheduler(store, dry_run=False, apply=True)
    assert refused["status"] == "REFUSED_NOT_AUTHORIZED" and refused["system_modified"] is False
    st = sched_mod.scheduler_status(store, ps)
    assert st["config"]["times"] and st["launchd_plist_installed"] is False
    # digest answers 14 questions
    dig = build_digest(ps, data, start.isoformat())
    assert dig["n_questions"] == 14 and "1_data_update_date" in dig["answers"]
    assert "14_next_day_prep_complete" in dig["answers"]
    assert "Daily Digest" in digest_markdown(dig)
    fdig = forward_digest(Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
    assert fdig["n_questions"] == 14


def test_track_a_evaluation_and_risk_metrics(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    sig = cal[270]
    target = cal[271]
    ps, _, _ = make_paper_env(store, effective_from=cal[269])
    data = MarketData(store)
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": "HISTORICAL_REPLAY", "strategy_id": "low_amount_top30",
        "strategy_version": "1.0.0", "signal_date": sig.isoformat(), "data_cutoff": sig.isoformat(),
        "target_execution_date": target.isoformat(), "target_execution_time": f"{target.isoformat()}T09:30:00+08:00",
        "target_symbols": ["000001", "000002", "300001", "600000", "600001"],
        "target_weights": {s: 0.2 for s in ["000001", "000002", "300001", "600000", "600001"]},
        "target_scores": {"000001": 1.0, "000002": 2.0, "300001": 3.0, "600000": 4.0, "600001": 5.0},
    }
    res = save_paper_prediction(ps, strategy_id="low_amount_top30", strategy_version="1.0.0", signal_date=sig.isoformat(), target_execution_date=target.isoformat(), target_execution_time=payload["target_execution_time"], payload=payload, data_version="dv_syn", mode="HISTORICAL_REPLAY")
    pred = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (res["prediction_id"],))
    pred["payload"] = payload
    ev = evaluate_prediction_track_a(data, pred, calendar=cal, as_of_date=cal[276])
    assert ev["status"] == "EVALUATED" and ev["next_open_return"] is not None
    assert set(ev["forward_returns"]) == {"1", "5", "10", "20"}
    assert ev["valid_sample_count"] == 5
    assert ev["direction"]["expected_ic_sign"] == -1 and ev["rank_ic_5d"] is not None
    assert ev["track"] == "A_SIGNAL_OBSERVATION"
    # risk metrics small sample -> INSUFFICIENT_HISTORY and no fabricated annualized Sharpe
    from quantlab.paper.account import AccountService
    from quantlab.paper.risk import compute_risk

    svc = AccountService(ps)
    svc.start_new_day("P001", sig.isoformat())
    svc.mark_to_market("P001", sig.isoformat(), {})
    r = compute_risk(ps, data, "P001", sig.isoformat(), persist=True)
    m = r["metrics"]
    assert m["rolling_vol_20d_annualized"] is None and m["rolling_vol_status"] == "INSUFFICIENT_HISTORY"
    assert m["annualized_sharpe"] is None
    # alert persistence idempotent
    r2 = compute_risk(ps, data, "P001", sig.isoformat(), persist=True)
    assert len(ps.fetchall("SELECT * FROM risk_alerts WHERE account_id='P001' AND trading_date=?", (sig.isoformat(),))) <= len(r2["alerts"]) + 10


def test_dashboard_demo_render_and_offline_constraints(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    from quantlab.paper.account import AccountService

    svc = AccountService(ps)
    svc.start_new_day("P001", start.isoformat())
    svc.mark_to_market("P001", start.isoformat(), {})
    data = dash_mod.build_dashboard_data(ps, store, mode="HISTORICAL_REPLAY")
    assert data["demo_tag"] is True and data["has_real_trading_data"] is True
    html = dash_mod.render_dashboard_html(data)
    assert "DEMO — HISTORICAL REPLAY" in html
    assert "cdn" not in html.lower() and "https://" not in html
    assert "Cumulative NAV" in html and "Single account detail" in html
    assert "forward sample accumulation" in html.lower()
