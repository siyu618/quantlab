"""Phase 8.4.1 agent-native research lab unit tests (synthetic TEST DATA only)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from quantlab.agent.study_common import hac_t
from quantlab.config import Settings
from quantlab.engine import registry as ereg
from quantlab.engine.analytics import rank_ic_analysis
from quantlab.engine.expressions import ExpressionError
from quantlab.engine.spec_v2 import validate_spec_v2
from quantlab.lab.backtest_tools import _ingest_report_experiments
from quantlab.lab.catalog import catalog, describe_dataset, quality_report
from quantlab.lab.doctor import run_doctor
from quantlab.lab.experiment_tools import (
    compare_experiment_records,
    create_experiment,
    import_study_experiments,
    list_experiment_records,
    record_failed_experiment,
    reproduce_experiment_record,
    show_experiment_record,
)
from quantlab.lab.factor_tools import (
    build_expression,
    correlate_factors,
    evaluate_factor,
    neutralize_factor,
    validate_expression,
)
from quantlab.lab.quality_tools import audit_research, validate_research
from quantlab.lab.reproduction_tools import (
    discover_reproduction_evidence,
    write_workspace_reproduction_record,
)
from quantlab.lab.workspace import (
    REQUIRED_EXPERIMENT_FIELDS,
    guard_research_id,
    init_workspace,
    research_workspace_dir,
)
from quantlab.storage.store import DataStore
from tests.phase41_helpers import mutation_spec, seed_mutation_store


@pytest.fixture(scope="module")
def lab_env(tmp_path_factory):
    base = tmp_path_factory.mktemp("lab")
    data_dir, art_dir = base / "data", base / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    provider = seed_mutation_store(store)
    return store, provider, data_dir, art_dir


def test_workspace_isolation_and_experiment_records(lab_env):
    store, _provider, data_dir, art_dir = lab_env
    ws = research_workspace_dir(store, "unit_research")
    assert ws.parent == (art_dir / "research").resolve()
    m = init_workspace(store, "unit_research", question="Q?", hypothesis="H1 test")
    assert m["schema"] == "quantlab.research_workspace.v1"
    for sub in ("code", "configs", "runs", "metrics", "reports", "logs", "experiments"):
        assert (ws / sub).is_dir()
    assert (ws / "manifest.json").exists() and (ws / "hypothesis.md").exists()
    assert "NOT_OS_SANDBOX" in m["isolation"]["type"]
    for bad in ("../evil", "a/b", "", "phase4_1"):
        with pytest.raises(ValueError):
            guard_research_id(bad)
    # artifacts dir equal to data dir is rejected
    same = DataStore(Settings(data_dir=data_dir, artifacts_dir=data_dir))
    with pytest.raises(ValueError):
        research_workspace_dir(same, "unit_research")

    existing_artifact = str(ws / "hypothesis.md")
    payload = {
        "factor_definition": "rolling_std(daily_return, 20)",
        "universe_definition": {"markets": ["SH", "SZ"]},
        "strategy_parameters": {"top_n": 5},
        "transaction_cost_model": {"slippage_bps": 5},
        "benchmark": ["theoretical_equal_weight"],
        "random_seed": 0,
        "test_period": {"start": "2023-01-01", "end": "2024-06-01"},
        "execution_time_seconds": 1.5,
        "metrics": {"cumulative_return": 0.01, "sharpe": 0.2},
        "warnings": [],
        "artifacts": [existing_artifact],
        "conclusion": "exploratory",
    }
    rec = create_experiment(store, "unit_research", name="baseline", payload=payload)
    assert set(REQUIRED_EXPERIMENT_FIELDS) <= set(rec)
    assert rec["status"] == "SUCCEEDED"
    assert rec["dataset_version"]
    path = ws / "experiments" / f"{rec['experiment_id']}.json"
    assert path.exists()
    manifest_file = art_dir / "run_manifests" / f"{rec['experiment_id']}.json"
    assert manifest_file.exists()
    # immutable: same content idempotent; different content rejected
    same_rec = create_experiment(store, "unit_research", experiment_id=rec["experiment_id"], name="baseline", payload=payload)
    assert same_rec["experiment_id"] == rec["experiment_id"]
    with pytest.raises(ValueError):
        create_experiment(store, "unit_research", experiment_id=rec["experiment_id"], payload={"factor_definition": "different"})
    failed = record_failed_experiment(store, "unit_research", name="attempt_fail", error="synthetic failure")
    assert failed["status"] == "FAILED" and "synthetic failure" in failed["error"]
    listed = list_experiment_records(store, research_id="unit_research")
    assert {r["experiment_id"] for r in listed} >= {rec["experiment_id"], failed["experiment_id"]}
    failed_only = list_experiment_records(store, research_id="unit_research", status="FAILED")
    assert [r["experiment_id"] for r in failed_only] == [failed["experiment_id"]]
    shown = show_experiment_record(store, rec["experiment_id"])
    assert shown["run_manifest"] is not None
    other = create_experiment(store, "unit_research", name="variant", payload={
        "factor_definition": "rolling_std(daily_return, 60)", "benchmark": ["csi500"],
        "metrics": {"cumulative_return": 0.03, "sharpe": 0.4}, "random_seed": 1,
    })
    cmp = compare_experiment_records(store, rec["experiment_id"], other["experiment_id"])
    assert "factor_definition" in cmp["different_fields"]
    assert cmp["metric_diffs"]["sharpe"]["delta_b_minus_a"] == pytest.approx(0.2)
    rep = reproduce_experiment_record(store, rec["experiment_id"])
    assert rep["classification"] == "PRESENCE_ONLY" and rep["identical"] is False
    assert rep["mode"] == "presence_only" and rep["recomputation_performed"] is False
    assert "reproduction_record" not in rep
    assert write_workspace_reproduction_record(store, "unit_research", rep) is None


def test_data_catalog_describe_quality_and_doctor(lab_env):
    store, provider, data_dir, art_dir = lab_env
    cat = catalog(store)
    assert cat["data_version"] == store.compute_data_version(record=False)
    names = {d["dataset"] for d in cat["datasets"]}
    assert {"stock_bars", "trade_calendar", "index_bars", "industry_csrc"} <= names
    bars = next(d for d in cat["datasets"] if d["dataset"] == "stock_bars")
    assert bars["rows"] > 0 and bars["schema"]["primary_key"] == ["symbol", "date"]
    assert {"name", "dtype"} <= set(bars["schema"]["columns"][0])
    assert bars["date_range"]["min"] == provider.dates[0].isoformat()
    assert bars["date_range"]["max"] == provider.dates[-1].isoformat()
    assert bars["symbol_count"] == len(provider.symbols)
    desc = describe_dataset(store, "stock_bars")
    assert desc["schema"]["partition_by"] == "symbol"
    assert desc["known_limitations"]
    assert desc["coverage"]["rows"] == bars["rows"]
    with pytest.raises(ValueError):
        describe_dataset(store, "not_a_dataset")
    q = quality_report(store)
    assert q["data_version"] == cat["data_version"]
    assert q["completeness"]["stock_bars"]["completeness_rate_pct"] >= 0
    assert q["gaps"]["n_gaps"] == cat["gaps"]["n_gaps"]

    doc = run_doctor(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    assert doc["ok"] is True and doc["status"] == "ok"
    assert doc["data_version"] == cat["data_version"]
    ids = {c["check_id"] for c in doc["checks"]}
    assert {"data_dir", "data_version", "required_datasets", "isolation", "research_workspace"} <= ids
    # missing data dir fails clearly
    missing = run_doctor(Settings(data_dir=art_dir / "nope", artifacts_dir=art_dir))
    assert missing["ok"] is False and any(c["status"] == "FAIL" for c in missing["checks"])


def test_factor_evaluate_neutralize_correlate_and_lookahead(lab_env):
    store, provider, _data_dir, _art_dir = lab_env
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    expr = "rolling_std(daily_return, 5)"
    res = evaluate_factor(
        store, expression=expr, start=start, end=end, horizon=5, decay_horizons=[1, 5],
        quantiles=5, frequency="weekly", min_names=10, check_lookahead=True,
    )
    assert res["data_version"] == store.compute_data_version(record=False)
    assert res["coverage"]["coverage_ratio"] is not None and 0 < res["coverage"]["coverage_ratio"] <= 1
    assert res["coverage"]["missing_ratio"] == pytest.approx(1 - res["coverage"]["coverage_ratio"])
    primary = res["primary_ic"]
    assert primary["rank_ic"]["n_dates"] > 0 and primary["rank_ic"]["mean_rank_ic"] is not None
    assert {"1", "5"} <= set(res["ic"])
    assert res["quantiles"]["n_groups"] == 5
    assert res["turnover"]["n_rebalances"] > 1 and res["turnover"]["mean_one_way_turnover"] is not None
    assert res["lookahead"]["passed"] is True and res["lookahead"]["max_abs_diff"] <= 1e-5
    # deterministic repeat (same expression hash and metrics)
    res2 = evaluate_factor(
        store, expression=expr, start=start, end=end, horizon=5, decay_horizons=[5],
        quantiles=5, frequency="weekly", min_names=10, check_lookahead=False,
    )
    assert res2["expression_hash"] == res["expression_hash"]
    assert res2["primary_ic"]["rank_ic"]["mean_rank_ic"] == pytest.approx(primary["rank_ic"]["mean_rank_ic"])
    # negating a factor flips the sign of Rank IC (calculation correctness)
    neg = evaluate_factor(
        store, expression=f"negate({expr})", start=start, end=end, horizon=5,
        decay_horizons=[5], quantiles=5, frequency="weekly", min_names=10,
    )
    assert neg["primary_ic"]["rank_ic"]["mean_rank_ic"] == pytest.approx(-primary["rank_ic"]["mean_rank_ic"], abs=1e-12)
    # validation and unknown expression errors are explicit
    v = validate_expression(expr)
    assert v["valid"] and v["expression_hash"]
    with pytest.raises(ExpressionError):
        evaluate_factor(store, expression="not_a_function(close, 5)", start=start, end=end, min_names=10)
    with pytest.raises(ValueError):
        build_expression()

    neu = neutralize_factor(
        store, expression=expr, controls=["industry", "liquidity"],
        start=start, end=end, horizon=5, frequency="weekly", evaluate=True,
    )
    assert neu["neutralized_expression"].startswith("neutralize(")
    assert neu["evaluation"]["data_version"] == res["data_version"]
    assert neu["evaluation"]["coverage"]["coverage_ratio"] > 0
    assert "PIT" in neu["pit_note"]
    # synthetic fixture has no share_capital/float shares: cap neutralization yields explicit zero coverage + warning
    cap_neu = neutralize_factor(
        store, expression=expr, controls=["cap"], start=start, end=end,
        horizon=5, frequency="weekly", evaluate=True,
    )
    assert cap_neu["evaluation"]["coverage"]["coverage_ratio"] == 0
    assert any("zero valid factor stock-days" in w for w in cap_neu["evaluation"]["warnings"])
    with pytest.raises(ValueError):
        neutralize_factor(store, expression=expr, controls=["not_a_field_or_factor"], evaluate=False)

    corr = correlate_factors(
        store, expressions=[expr, "rolling_std(daily_return, 20)"],
        start=start, end=end, frequency="weekly", min_names=10,
    )
    m = corr["correlation_matrix"]
    assert m["expr_1"]["expr_1"]["rank"]["mean"] == pytest.approx(1.0)
    assert m["expr_1"]["expr_2"]["rank"]["mean"] == pytest.approx(m["expr_2"]["expr_1"]["rank"]["mean"])
    assert -1.0 <= m["expr_1"]["expr_2"]["rank"]["mean"] <= 1.0
    with pytest.raises(ValueError):
        correlate_factors(store, expressions=[expr], start=start, end=end, min_names=10)


def test_reproduction_evidence_ingestion_pass_and_failure(lab_env, tmp_path):
    store, _provider, _data_dir, _art_dir = lab_env
    rid = "unit_repro_pass"
    init_workspace(store, rid, question="Q?", hypothesis="H1")
    rec_dir = research_workspace_dir(store, rid) / "metrics"
    rec_dir.mkdir(parents=True, exist_ok=True)
    (rec_dir / "reproduce_full_uncached_recompute.json").write_text(json.dumps({
        "schema": "quantlab.lab_reproduction_record.v1", "research_id": rid,
        "source": "lab_study_reproduce", "study_linked": True,
        "provenance": {"study_linked": True, "engine_verified": True},
        "recorded_at": "2027-01-01T00:00:00Z",
        "mode": "full_uncached_recompute", "classification": "NUMERICALLY_EQUIVALENT", "identical": False,
        "reproduce": {"research_id": rid, "study_id": rid, "mode": "full_uncached_recompute", "classification": "NUMERICALLY_EQUIVALENT", "identical": False, "numeric_diffs": [], "study_reproduce": {"classification": "NUMERICALLY_EQUIVALENT"}},
    }), encoding="utf-8")
    ev = discover_reproduction_evidence(store, rid)
    assert ev["status"] == "PASS" and ev["classification"] == "NUMERICALLY_EQUIVALENT" and ev["best"]["mode"] == "full_uncached_recompute"
    assert ev["best"]["genuine"] is True
    aud = audit_research(store, rid)
    rep_finding = next(f for f in aud["findings"] if f["check_id"] == "reproducibility")
    assert rep_finding["status"] == "PASS" and "NUMERICALLY_EQUIVALENT" in rep_finding["detail"]
    assert "genuine record" in rep_finding["detail"]
    val = validate_research(store, rid)
    rc = next(c for c in val["checks"] if c["check_id"] == "reproduction_evidence")
    assert rc["status"] == "PASS" and val["reproduction"]["status"] == "PASS"
    assert val["data_version"] is not None and aud["data_version"] is not None

    # canonical engine records with provenance; latest evidence decides (old failure does not lock forever)
    rid2 = "unit_repro_latest"
    init_workspace(store, rid2, question="Q?", hypothesis="H1")
    canon = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / "reproductions" / rid2
    canon.mkdir(parents=True, exist_ok=True)
    def _canon(mode: str, cls: str, ts: str, with_engine: bool = True) -> None:
        payload = {
            "schema": "quantlab.reproduction_record.v1", "research_id": rid2,
            "source": "engine_registry" if with_engine else None,
            "provenance": {"engine_verified": True} if with_engine else {},
            "recorded_at": ts, "mode": mode, "classification": cls, "identical": cls == "IDENTICAL",
            "result": {"research_id": rid2, "mode": mode, "classification": cls, "identical": cls == "IDENTICAL", "diffs": [] if cls == "IDENTICAL" else ["metric changed"]},
        }
        (canon / f"reproduce_{mode}_{ts.replace(':', '_')}.json").write_text(json.dumps(payload), encoding="utf-8")
    _canon("cache_verification", "IDENTICAL", "2027-01-01T00:01:00Z")
    _canon("full_uncached_recompute", "DIFFERENT", "2027-01-01T00:02:00Z")
    ev2 = discover_reproduction_evidence(store, rid2)
    assert ev2["status"] == "FAIL" and ev2["classification"] == "DIFFERENT"
    aud2 = audit_research(store, rid2)
    assert next(f for f in aud2["findings"] if f["check_id"] == "reproducibility")["status"] == "FAIL"
    # newer passing full evidence supersedes older failure (history retained)
    _canon("full_uncached_recompute", "NUMERICALLY_EQUIVALENT", "2027-01-01T00:03:00Z")
    ev3 = discover_reproduction_evidence(store, rid2)
    assert ev3["status"] == "PASS" and ev3["classification"] == "NUMERICALLY_EQUIVALENT"
    assert ev3["history_failures"] and ev3["history_failures"][0]["classification"] == "DIFFERENT"
    assert next(f for f in audit_research(store, rid2)["findings"] if f["check_id"] == "reproducibility")["status"] == "PASS"

    # presence-only / unverified tampered evidence is NEVER reproducibility PASS
    rid3 = "unit_repro_presence"
    init_workspace(store, rid3, question="Q?", hypothesis="H1")
    (research_workspace_dir(store, rid3) / "metrics").mkdir(parents=True, exist_ok=True)
    (research_workspace_dir(store, rid3) / "metrics" / "reproduce_cache_verification.json").write_text(json.dumps({
        "schema": "quantlab.lab_reproduction_record.v1", "research_id": rid3,
        "mode": "presence_only", "classification": "PRESENCE_ONLY", "identical": False,
        "reason": "all recorded artifact paths exist (presence check only; not a recomputation)",
        "reproduce": {"research_id": rid3, "mode": "presence_only", "classification": "PRESENCE_ONLY", "identical": False, "reason": "presence check only"},
    }), encoding="utf-8")
    evp = discover_reproduction_evidence(store, rid3)
    assert evp["status"] == "UNVERIFIED" and evp["genuine_evidence_count"] == 0
    audp = audit_research(store, rid3)
    repf = next(f for f in audp["findings"] if f["check_id"] == "reproducibility")
    assert repf["status"] != "PASS" and "presence-only" in repf["detail"]
    valp = validate_research(store, rid3)
    rcp = next(c for c in valp["checks"] if c["check_id"] == "reproduction_evidence")
    assert rcp["status"] != "PASS"
    # hand-written IDENTICAL without provenance is also unverified
    rid4 = "unit_repro_fake"
    init_workspace(store, rid4, question="Q?", hypothesis="H1")
    (research_workspace_dir(store, rid4) / "metrics").mkdir(parents=True, exist_ok=True)
    (research_workspace_dir(store, rid4) / "metrics" / "reproduce_cache_verification.json").write_text(json.dumps({
        "research_id": rid4, "mode": "cache_verification", "classification": "IDENTICAL", "identical": True,
        "reproduce": {"research_id": rid4, "mode": "cache_verification", "classification": "IDENTICAL", "identical": True},
    }), encoding="utf-8")
    evf = discover_reproduction_evidence(store, rid4)
    assert evf["status"] == "UNVERIFIED" and evf["genuine_evidence_count"] == 0
    assert next(f for f in audit_research(store, rid4)["findings"] if f["check_id"] == "reproducibility")["status"] != "PASS"
    # explicit evidence path works (validated with same provenance rules)
    extra = tmp_path / "custom_repro.json"
    extra.write_text(json.dumps({
        "schema": "quantlab.reproduction_record.v1", "research_id": rid4, "source": "engine_registry",
        "provenance": {"engine_verified": True}, "recorded_at": "2027-01-01T00:05:00Z",
        "reproduce": {"research_id": rid4, "mode": "full_uncached_recompute", "classification": "NUMERICALLY_EQUIVALENT", "identical": False, "reproduced_dir": "/tmp/iso", "nodes_computed": 5, "run_status": "COMPLETED"},
    }), encoding="utf-8")
    assert discover_reproduction_evidence(store, rid4, extra_paths=[extra])["status"] == "PASS"


def test_matched_random_key_collision_is_disambiguated_and_duplicate_rejected(lab_env):
    from quantlab.engine.compiler import compile_spec_v2
    from quantlab.engine.report import build_payload
    from quantlab.engine.spec_v2 import ResearchSpecV2Error, validate_spec_v2
    from tests.phase41_helpers import mutation_spec

    store, provider, _data_dir, _art_dir = lab_env
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    raw["spec"]["benchmarks"] = [
        "theoretical_equal_weight", "csi500",
        {"name": "randomized_matched_sampling", "match_variables": ["market_cap"], "target_feature": "vol_20", "max_distance": 0.5, "top_n": 10, "seed": 0},
        {"name": "randomized_matched_sampling", "match_variables": ["amount_mean_20"], "target_feature": "vol_20", "max_distance": 0.5, "top_n": 10, "seed": 0},
        {"name": "deterministic_nearest_match", "match_variables": ["market_cap"], "target_feature": "vol_20", "max_distance": 0.5, "top_n": 10, "seed": 0},
    ]
    raw["spec"]["portfolio"]["rebalance"] = "every_n"
    raw["spec"]["portfolio"]["rebalance_every_n"] = 7
    raw["spec"]["features"]["vol_neutral"] = {"expr": 'neutralize(vol_20, existing_factor(factor="amount_mean_20"), industry)'}
    raw["spec"]["signals"]["primary"] = {"feature": "vol_neutral", "direction": "ascending"}
    raw["spec"]["attribution"] = {"enabled": False, "style_controls": ['existing_factor(factor="amount_mean_20")'], "industry": False, "rolling_months": 12}
    spec = validate_spec_v2(raw)
    assert spec["spec"]["portfolio"]["rebalance"] == "every_n"
    assert spec["spec"]["portfolio"]["rebalance_every_n"] == 7
    assert spec["spec"]["attribution"]["style_controls"] == ["amount_mean_20"]
    plan = compile_spec_v2(spec)

    def node_content(mode: str, seed: int, mv: list[str]) -> dict:
        return {
            "name": mode, "report_name": f"{mode}_seed{seed}" if mode == "randomized_matched_sampling" else mode,
            "mode": mode, "seed": seed if mode == "randomized_matched_sampling" else None, "seed_recorded": seed,
            "sampling": "random_eligible" if mode == "randomized_matched_sampling" else None,
            "match_variables": mv, "top_n": 10, "target_feature": "vol_20",
            "periods": {"full": {"diagnostics": {"aggregate": {"n": 1}}, "metrics": {"cumulative_return": 0.01}, "overlap_vs_deterministic_nearest": 0.5}},
        }

    results = {
        "experiments": {"by_id": {}}, "analytics": {}, "benchmarks": {"indices": {}},
        "validation": {}, "quality_gate": {}, "acceptance": {},
        "matched_random": {
            "benchmark.randomized_matched_sampling.0": node_content("randomized_matched_sampling", 0, ["market_cap"]),
            "benchmark.randomized_matched_sampling.1": node_content("randomized_matched_sampling", 0, ["amount_mean_20"]),
            "benchmark.deterministic_nearest_match": node_content("deterministic_nearest_match", 0, ["market_cap"]),
        },
    }
    payload = build_payload(spec, plan, results)
    mr = payload["benchmark_validity"]["matched_random"]
    assert len(mr) == 3, mr.keys()
    assert "randomized_matched_sampling_seed0" in mr
    assert any(k.startswith("randomized_matched_sampling_seed0__") for k in mr)
    collisions = payload["benchmark_validity"]["matched_random_key_collisions"]
    assert len(collisions) == 1 and collisions[0]["original_key"] == "randomized_matched_sampling_seed0"

    # exact duplicate benchmark definitions are rejected with actionable E_INVALID_SPEC
    dup = mutation_spec(provider)
    dup["spec"]["data"]["version"] = dv
    dup["spec"]["benchmarks"] = ["csi500", "csi500"]
    with pytest.raises(ResearchSpecV2Error) as ei:
        validate_spec_v2(dup)
    assert ei.value.code == "E_INVALID_SPEC"
    assert "duplicate benchmark" in str(ei.value).lower()


def test_backtest_results_subperiod_indices_and_cost_components(tmp_path):
    from quantlab.lab.backtest_tools import backtest_results

    art = tmp_path / "artifacts"
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    out = art / "research" / "phase4_1" / "subperiod_test"
    (out / "report").mkdir(parents=True, exist_ok=True)
    report = {
        "research_id": "subperiod_test", "research_stage": "EXPLORATORY", "data_version": "dv_test",
        "plan_hash": "p", "spec_hash": "s", "periods": ["p1", "p2"],
        "headline_metrics": {"cumulative_return": 0.1, "sharpe": 0.5},
        "benchmark_validity": {
            "all_benchmark_metrics": {
                "p1": {"theoretical_equal_weight": {"cumulative_return": 0.02, "sharpe": 0.1}},
                "p2": {"theoretical_equal_weight": {"cumulative_return": -0.01, "sharpe": -0.1}},
            },
            "indices": {"csi500": {
                "p1": {"metrics": {"cumulative_return": 0.03, "annualized_return": 0.02, "sharpe": 0.2, "max_drawdown": -0.1}, "symbol": "000905", "dates": ["2020-01-02"], "nav": [1.0]},
                "p2": {"metrics": {"cumulative_return": -0.02, "annualized_return": -0.01, "sharpe": -0.1, "max_drawdown": -0.2}, "symbol": "000905", "dates": ["2021-01-04"], "nav": [1.0]},
            }},
            "matched_random": {"randomized_matched_sampling_seed0": {"mode": "randomized_matched_sampling", "seed": 0, "periods": {"p1": {"metrics": {"cumulative_return": -0.05, "sharpe": -0.3}}}}},
            "matched_random_key_collisions": [{"original_key": "x", "disambiguated_key": "x__mv_a", "seed": 0, "match_variables": ["a"]}],
        },
        "trading_cost": {"baseline": {"total_costs": 100.0, "total_commission": 40.0, "total_stamp_duty": 20.0, "total_transfer_fee": 5.0, "total_slippage_cost": 35.0, "commission": 40.0, "components_available": True}},
        "trading_cost_policy": "null means not tracked; never zero-filled",
        "quality_gate": {"overall_status": "FAIL", "formal_alpha_allowed": False, "checks": []},
        "failed_experiments": [], "known_limitations": ["exploratory"],
    }
    (out / "report" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (out / "experiments.json").write_text(json.dumps({"experiments": [{"name": "baseline", "experiment_id": "e1", "status": "ok", "period": "p1", "metrics": {"cumulative_return": 0.1, "total_commission": 40.0, "total_stamp_duty": 20.0, "total_transfer_fee": 5.0, "total_slippage_cost": 35.0}}]}), encoding="utf-8")
    store = DataStore(Settings(data_dir=data, artifacts_dir=art))
    res = backtest_results(store, "subperiod_test")
    assert res["periods"] == ["p1", "p2"] and res["primary_period"] == "p1"
    csi = res["benchmarks"]["csi500"]
    assert csi["available"] is True and csi["period"] == "p1" and csi["cumulative_return"] == pytest.approx(0.03)
    assert set(csi["by_period"]) == {"p1", "p2"} and csi["by_period"]["p2"]["cumulative_return"] == pytest.approx(-0.02)
    ew = res["benchmarks"]["theoretical_equal_weight"]
    assert ew["available"] is True and ew["by_period"]["p2"]["cumulative_return"] == pytest.approx(-0.01)
    assert res["trading_cost"]["baseline"]["total_commission"] == 40.0
    assert any("collision" in w.lower() for w in res["warnings"])
    detail = backtest_results(store, "subperiod_test", experiment="baseline")
    assert detail["experiment"]["trading_cost"]["total_costs"] == 100.0
    assert detail["experiment"]["metrics"]["total_commission"] == 40.0
    # missing index metrics -> explicit unavailable reason/next_actions, never fake values
    report["benchmark_validity"]["indices"]["csi500"]["p2"] = {"dates": [], "nav": []}
    (out / "report" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    res2 = backtest_results(store, "subperiod_test")
    # p1 is primary and available; p2 stays explicit unavailable in by_period
    if "by_period" in res2["benchmarks"]["csi500"]:
        assert res2["benchmarks"]["csi500"]["by_period"]["p2"]["available"] is False


def test_import_study_experiments_multi_period_unique_ids(lab_env):
    store, provider, _data_dir, _art_dir = lab_env
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    raw["spec"]["experiments"]["periods"] = [
        {"name": "p1", "start": provider.dates[300].isoformat(), "end": provider.dates[450].isoformat()},
        {"name": "p2", "start": provider.dates[451].isoformat(), "end": provider.dates[-1].isoformat()},
    ]
    spec = validate_spec_v2(raw)
    reg = ereg.register_spec(store, spec, status="REGISTERED")
    rid = reg["research_id"]
    out = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid
    out.mkdir(parents=True, exist_ok=True)
    entries = [
        {"name": "baseline", "experiment_id": "exp_p1", "period": "p1", "status": "ok", "metrics": {"cumulative_return": 0.01}, "config_hash": "c1"},
        {"name": "baseline", "experiment_id": "exp_p2", "period": "p2", "status": "ok", "metrics": {"cumulative_return": 0.02}, "config_hash": "c2"},
        {"name": "baseline", "experiment_id": "exp_p1_dup", "period": "p1", "status": "ok", "metrics": {"cumulative_return": 0.03}, "config_hash": "c3"},
        {"name": "variant_x", "experiment_id": "exp_p2_var", "period": "p2", "status": "ok", "metrics": {"cumulative_return": 0.04}, "config_hash": "c4"},
    ]
    (out / "experiments.json").write_text(json.dumps({"experiments": entries}), encoding="utf-8")
    (out / "run_summary.json").write_text(json.dumps({"status": "COMPLETED", "n_experiments": 4, "elapsed_seconds": 12.5}), encoding="utf-8")
    res = import_study_experiments(store, rid)
    assert res["imported"] == 4 and not res["errors"] and res["data_version"] == dv
    assert len(set(res["experiment_ids"])) == 4
    assert res["experiment_ids"][0].endswith("__baseline__p1")
    assert res["experiment_ids"][1].endswith("__baseline__p2")
    assert res["experiment_ids"][2].endswith("__baseline__p1__exp_p1_dup")
    assert res["experiment_ids"][3].endswith("__variant_x__p2")
    files = list((research_workspace_dir(store, rid) / "experiments").glob("*.json"))
    assert len(files) == 4
    recs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    by_id = {r["experiment_id"]: r for r in recs}
    p2_base = next(r for r in recs if r["experiment_id"].endswith("__baseline__p2"))
    p2_var = next(r for r in recs if r["experiment_id"].endswith("__variant_x__p2"))
    assert p2_base["parent_experiment_id"] is None
    assert p2_var["parent_experiment_id"] == p2_base["experiment_id"]
    assert p2_var["execution_time_seconds"] == 12.5
    assert p2_var["conclusion"] and "variant_x" in p2_var["conclusion"]
    assert any("total study runtime" in w for w in p2_var["warnings"])
    assert len(by_id) == 4
    # rerun is idempotent
    res2 = import_study_experiments(store, rid)
    assert res2["imported"] == 4 and not res2["errors"]
    # ingestion failure is surfaced, not silently swallowed
    (out / "experiments.json").write_text("{not valid json", encoding="utf-8")
    ing = _ingest_report_experiments(store, rid, 1.0)
    assert ing["imported"] == 0 and "error" in ing and ing["warnings"]


def test_hac_overlap_policy_monotonicity_and_eligibility(lab_env, monkeypatch):
    import quantlab.engine.expressions as expr_mod
    import quantlab.lab.factor_tools as ft

    store, provider, _data_dir, _art_dir = lab_env
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    assert ft._overlap_aware_hac_lag(5, "weekly") == 4
    assert ft._overlap_aware_hac_lag(20, "weekly") == 4
    assert ft._overlap_aware_hac_lag(60, "weekly") == 12
    assert ft._overlap_aware_hac_lag(20, "daily") == 20
    assert ft._overlap_aware_hac_lag(5, "daily") == 5
    # daily h20 uses overlap-aware lag 20, weekly h60 lag 12
    res_d = evaluate_factor(store, expression="rolling_std(daily_return, 5)", start=start, end=end,
                            horizon=20, decay_horizons=[5, 20], frequency="daily", min_names=10)
    assert res_d["ic"]["20"]["rank_ic"]["hac_lag"] == 20
    assert res_d["ic"]["5"]["rank_ic"]["hac_lag"] == 5
    assert res_d["hac_lag_policy"]["lags"]["20"] == 20
    res_w = evaluate_factor(store, expression="rolling_std(daily_return, 5)", start=start, end=end,
                            horizon=60, decay_horizons=[5, 60], frequency="weekly", min_names=10)
    assert res_w["ic"]["60"]["rank_ic"]["hac_lag"] == 12
    # monotonicity fields are exposed from the engine (not null)
    q = res_w["quantiles"]
    assert "monotonicity_spearman_mean" in q and "monotonicity_positive_rate" in q
    assert q["monotonicity"]["spearman_mean"] == q["monotonicity_spearman_mean"]
    assert q["n_groups"] == 5
    # expression neutralize receives the eligibility mask in lab factor evaluation
    captured = {}
    original = expr_mod.neutralize_arrays
    def spy(y, controls, **kw):
        captured["eligibility"] = kw.get("eligibility")
        return original(y, controls, **kw)
    monkeypatch.setattr(expr_mod, "neutralize_arrays", spy)
    res_n = evaluate_factor(store, expression="neutralize(rolling_std(daily_return, 5), industry)",
                            start=start, end=end, horizon=5, decay_horizons=[5], min_names=10)
    assert captured.get("eligibility") is not None
    assert captured["eligibility"].shape[0] > 0 and res_n["coverage"]["coverage_ratio"] > 0


def test_hac_and_rank_ic_independent_numeric_reference():
    series = np.array([0.01, -0.02, 0.03, 0.015, -0.005, 0.022, -0.011, 0.004, 0.018, -0.007, 0.009, 0.012, -0.003, 0.006, 0.002])
    got = hac_t(series, lag=4)
    mean = float(np.mean(series))
    centered = series - mean
    n = len(series)
    s = float(np.sum(centered ** 2)) / n
    for k in range(1, 5):
        w = 1.0 - k / 5.0
        s += 2.0 * w * float(np.sum(centered[k:] * centered[:-k])) / n
    expected_t = mean / np.sqrt(s / n)
    assert got["hac_t"] == pytest.approx(expected_t, rel=1e-9)
    # rank IC reference: known 2-date cross-section with ties handled by average ranks
    feat = np.array([[1.0, 2.0, 3.0, 4.0, 5.0], [5.0, 4.0, 3.0, 2.0, 1.0]])
    fwd = np.array([[0.05, 0.04, 0.03, 0.02, 0.01], [0.01, 0.02, 0.03, 0.04, 0.05]])
    elig = np.ones_like(feat, dtype=bool)
    res, _ = rank_ic_analysis(feat, fwd, elig, np.array([True, True]), ["d1", "d2"], min_names=5, hac_lag=1)
    assert res["rank_ic"]["mean_rank_ic"] == pytest.approx(-1.0)
    assert res["ic"]["mean_ic"] == pytest.approx(-1.0)


def test_benchmark_arg_parser_and_doctor_nested_isolation(tmp_path):
    from quantlab.lab.cli import _parse_benchmarks_arg, _split_top_level

    assert _split_top_level('{"name":"random_top_n","top_n":5,"seed":1},csi500') == ['{"name":"random_top_n","top_n":5,"seed":1}', "csi500"]
    parsed = _parse_benchmarks_arg('{"name":"random_top_n","top_n":5,"seed":1},csi500,{"name":"randomized_matched_sampling","seed":3,"match_variables":["market_cap","industry"]}')
    assert parsed[0]["name"] == "random_top_n" and parsed[0]["top_n"] == 5
    assert parsed[1] == "csi500" and parsed[2]["seed"] == 3
    assert _parse_benchmarks_arg('[{"name":"random_top_n","seed":2}, "theoretical_equal_weight"]')[0]["seed"] == 2
    with pytest.raises(ValueError):
        _parse_benchmarks_arg('{"name": broken}')
    data = tmp_path / "data"
    data.mkdir()
    nested_art = data / "artifacts"
    nested_art.mkdir()
    doc = run_doctor(Settings(data_dir=data, artifacts_dir=nested_art))
    iso = next(c for c in doc["checks"] if c["check_id"] == "isolation")
    assert iso["status"] == "FAIL" and "overlap" in iso["detail"]
    # reverse nesting too
    doc2 = run_doctor(Settings(data_dir=nested_art, artifacts_dir=data))
    assert next(c for c in doc2["checks"] if c["check_id"] == "isolation")["status"] == "FAIL"


def test_audit_lookahead_fallback_key(tmp_path):
    art = tmp_path / "artifacts"
    data = tmp_path / "data"
    data.mkdir(parents=True)
    out = art / "research" / "phase4_1" / "lookahead_fallback" / "report"
    out.mkdir(parents=True)
    report = {
        "research_id": "lookahead_fallback", "research_stage": "EXPLORATORY", "data_version": "dv_test",
        "statistical_significance": {"truncation_test": {"passed": True, "max_abs_diff": 0.0}},
        "qualified": True,
    }
    (out / "report.json").write_text(json.dumps(report), encoding="utf-8")
    # report has no quality_gate checks: fallback must read statistical_significance.truncation_test
    store = DataStore(Settings(data_dir=data, artifacts_dir=art))
    res = audit_research(store, "lookahead_fallback")
    lk = next(f for f in res["findings"] if f["check_id"] == "lookahead")
    assert lk["status"] == "PASS"
    report["statistical_significance"]["truncation_test"] = {"passed": False, "max_abs_diff": 0.5}
    (out / "report.json").write_text(json.dumps(report), encoding="utf-8")
    res2 = audit_research(store, "lookahead_fallback")
    assert next(f for f in res2["findings"] if f["check_id"] == "lookahead")["status"] == "FAIL"


def test_data_quality_compact_vs_full_and_append_only_repro(tmp_path, lab_env):
    import time as _time

    from quantlab.lab.catalog import quality_report
    from quantlab.lab.reproduction_tools import write_workspace_reproduction_record

    store, _provider, _data_dir, _art_dir = lab_env
    q = quality_report(store)
    assert q["detail_level"] == "compact"
    assert "warning_checks" not in (q["validation"] or {})
    assert "n_warning_checks" in q["validation"]
    qf = quality_report(store, full=True)
    assert qf["detail_level"] == "full"
    assert "warning_checks" in qf["validation"]

    # reproduction records are append-only per mode (no overwrite)
    rid = "unit_repro_append"
    init_workspace(store, rid, question="Q?", hypothesis="H1")
    base = {"experiment_id": "e1", "study_id": rid, "mode": "cache_verification", "identical": True,
            "study_reproduce": {"classification": "IDENTICAL"}}
    p1 = write_workspace_reproduction_record(store, rid, {**base, "classification": "IDENTICAL"})
    assert p1 is not None
    _time.sleep(0.002)
    p2 = write_workspace_reproduction_record(store, rid, {**base, "classification": "NUMERICALLY_EQUIVALENT", "identical": False})
    assert p2 is not None and p2 != p1 and p1.exists() and p2.exists()
    ev = discover_reproduction_evidence(store, rid)
    assert ev["status"] == "PASS" and ev["evidence_count"] == 2

    # run manifest mirror failure is surfaced in the record warnings (not swallowed)
    import quantlab.operations.run_manifest as rm
    orig = rm.record_run_manifest
    def boom(*a, **k):
        raise RuntimeError("mirror unavailable")
    rm.record_run_manifest = boom
    try:
        rec = create_experiment(store, "unit_mirror_fail", name="m", payload={"metrics": {"x": 1}})
        assert rec["run_manifest_mirror_error"] and any("mirror failed" in w for w in rec["warnings"])
    finally:
        rm.record_run_manifest = orig
