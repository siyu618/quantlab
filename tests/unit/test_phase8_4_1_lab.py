"""Phase 8.4.1 agent-native research lab unit tests (synthetic TEST DATA only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quantlab.config import Settings
from quantlab.engine.expressions import ExpressionError
from quantlab.lab.catalog import catalog, describe_dataset, quality_report
from quantlab.lab.doctor import run_doctor
from quantlab.lab.experiment_tools import (
    compare_experiment_records,
    create_experiment,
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
from quantlab.lab.reproduction_tools import discover_reproduction_evidence
from quantlab.lab.workspace import (
    REQUIRED_EXPERIMENT_FIELDS,
    guard_research_id,
    init_workspace,
    research_workspace_dir,
)
from quantlab.storage.store import DataStore
from tests.phase41_helpers import seed_mutation_store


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
        "artifacts": [],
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
    assert rep["mode"] == "cache_verification" and rep["classification"] in ("IDENTICAL", "MISSING_ARTIFACT")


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
        "mode": "full_uncached_recompute", "classification": "NUMERICALLY_EQUIVALENT", "identical": False,
        "reproduce": {"research_id": rid, "mode": "full_uncached_recompute", "classification": "NUMERICALLY_EQUIVALENT", "identical": False, "numeric_diffs": []},
    }), encoding="utf-8")
    ev = discover_reproduction_evidence(store, rid)
    assert ev["status"] == "PASS" and ev["classification"] == "NUMERICALLY_EQUIVALENT" and ev["best"]["mode"] == "full_uncached_recompute"
    aud = audit_research(store, rid)
    rep_finding = next(f for f in aud["findings"] if f["check_id"] == "reproducibility")
    assert rep_finding["status"] == "PASS" and "NUMERICALLY_EQUIVALENT" in rep_finding["detail"]
    val = validate_research(store, rid)
    rc = next(c for c in val["checks"] if c["check_id"] == "reproduction_evidence")
    assert rc["status"] == "PASS" and val["reproduction"]["status"] == "PASS"

    # canonical engine record under phase4_1/reproductions is also ingested
    rid2 = "unit_repro_fail"
    init_workspace(store, rid2, question="Q?", hypothesis="H1")
    canon = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / "reproductions" / rid2
    canon.mkdir(parents=True, exist_ok=True)
    (canon / "reproduce_cache_verification.json").write_text(json.dumps({
        "schema": "quantlab.reproduction_record.v1", "research_id": rid2, "mode": "cache_verification",
        "classification": "IDENTICAL", "identical": True,
        "result": {"research_id": rid2, "mode": "cache_verification", "classification": "IDENTICAL", "identical": True},
    }), encoding="utf-8")
    (canon / "reproduce_full_uncached_recompute.json").write_text(json.dumps({
        "schema": "quantlab.reproduction_record.v1", "research_id": rid2, "mode": "full_uncached_recompute",
        "classification": "DIFFERENT", "identical": False,
        "result": {"research_id": rid2, "mode": "full_uncached_recompute", "classification": "DIFFERENT", "identical": False, "diffs": ["metric changed"]},
    }), encoding="utf-8")
    ev2 = discover_reproduction_evidence(store, rid2)
    assert ev2["status"] == "FAIL" and ev2["classification"] == "DIFFERENT"
    aud2 = audit_research(store, rid2)
    rep_finding2 = next(f for f in aud2["findings"] if f["check_id"] == "reproducibility")
    assert rep_finding2["status"] == "FAIL"
    # explicit evidence path works even outside canonical discovery roots
    extra = tmp_path / "custom_repro.json"
    extra.write_text(json.dumps({"reproduce": {"research_id": rid2, "mode": "cache_verification", "classification": "IDENTICAL", "identical": True}}), encoding="utf-8")
    assert discover_reproduction_evidence(store, rid2, extra_paths=[extra])["evidence_count"] >= 3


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
