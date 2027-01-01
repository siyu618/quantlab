"""Phase 8.4.1 agent-native research lab unit tests (synthetic TEST DATA only)."""

from __future__ import annotations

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
