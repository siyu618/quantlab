"""Phase 4.1 generic declarative engine tests (synthetic TEST DATA only, offline)."""

from __future__ import annotations

import bisect
import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl
import pytest

from quantlab.config import Settings
from quantlab.engine import operators as ops
from quantlab.engine import registry as ereg
from quantlab.engine.compiler import compile_spec_v2, explain_plan
from quantlab.engine.executor import execute_plan
from quantlab.engine.expander import ExperimentBudgetError, apply_overrides
from quantlab.engine.expressions import (
    ExpressionError,
    evaluate_dense,
    expression_deps,
    normalize_expression,
    parse_expression,
)
from quantlab.engine.lineage import (
    LineageStore,
    cache_key,
    component_code_fingerprint,
)
from quantlab.engine.matched_random import jaccard_overlap, run_matched_random
from quantlab.engine.spec_v2 import (
    ResearchSpecV2Error,
    load_spec_v2,
    spec_hash,
    validate_spec_v2,
)
from quantlab.storage.store import DataStore
from tests.phase41_helpers import MutationSyntheticProvider, mutation_spec, seed_mutation_store


# ------------------------------------------------------------------ fixtures
@pytest.fixture(scope="module")
def synth_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("phase41_synth")
    store = DataStore(Settings(data_dir=tmp / "data", artifacts_dir=tmp / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    spec = validate_spec_v2(raw)
    return {"store": store, "lineage": LineageStore(store), "provider": provider, "spec": spec, "dv": dv, "tmp": tmp}


@pytest.fixture
def fresh_env(tmp_path: Path) -> dict[str, Any]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    spec = validate_spec_v2(raw)
    return {"store": store, "lineage": LineageStore(store), "provider": provider, "spec": spec, "dv": dv, "tmp": tmp_path}


def _run(env: dict[str, Any], spec: dict[str, Any], *, force: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = compile_spec_v2(spec, store=env["store"], lineage=env["lineage"])
    res = execute_plan(env["store"], plan, lineage=env["lineage"], force=force)
    assert res["status"] == "COMPLETED", res.get("error")
    return plan, res


def _exp_key(plan: dict[str, Any]) -> str:
    exps = [n["node_id"] for n in plan["nodes"] if n["node_id"].startswith("experiment.")]
    assert len(exps) == 1
    return exps[0]


def _exp_record(env: dict[str, Any], res: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    aid = res["artifact_ids"][_exp_key(plan)]
    return env["lineage"].get_content(aid)


# --------------------------------------------------- independent reference helpers
def _rank01(x: np.ndarray) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    vals = x[ok]
    n = len(vals)
    if n == 0:
        return out
    order = np.argsort(vals, kind="mergesort")
    sv = vals[order]
    ranks = np.empty(n, dtype=np.float64)
    i = 0
    while i < n:
        j = i + 1
        while j < n and sv[j] == sv[i]:
            j += 1
        ranks[i:j] = 0.5 * (i + j - 1)
        i = j
    inv = np.empty(n, dtype=np.int64)
    inv[order] = np.arange(n)
    out[ok] = ranks[inv] / max(n - 1, 1)
    return out


def _eligible_syms(prov: MutationSyntheticProvider, signal_date: Any, *, min_listing_days: int = 250, markets: tuple[str, ...] = ("SH", "SZ")) -> list[str]:
    dates = prov.dates
    idx = dates.index(signal_date)
    out = []
    for sym in prov.symbols:
        if prov.exchanges[sym] not in markets:
            continue
        list_pos = bisect.bisect_left(dates, prov.list_dates[sym])
        age = (idx + 1) - list_pos
        if age < min_listing_days:
            continue
        out.append(sym)
    return sorted(out)


def _vol_values(prov: MutationSyntheticProvider, signal_date: Any, syms: list[str], window: int = 20) -> dict[str, float]:
    idx = prov.dates.index(signal_date)
    out = {}
    for sym in syms:
        closes = prov.closes[sym]
        rets = [closes[t] / closes[t - 1] - 1.0 for t in range(idx - window + 1, idx + 1)]
        out[sym] = float(np.std(np.asarray(rets, dtype=np.float64), ddof=1))
    return out


def _expected_selection(
    prov: MutationSyntheticProvider, signal_date: Any, *, top_n: int = 30, window: int = 20,
    direction: str = "ascending", min_listing_days: int = 250, markets: tuple[str, ...] = ("SH", "SZ"),
    industry_neutral: bool = False,
) -> list[str]:
    syms = _eligible_syms(prov, signal_date, min_listing_days=min_listing_days, markets=markets)
    vals = _vol_values(prov, signal_date, syms, window=window)
    if industry_neutral:
        y = _rank01(np.array([vals[s] for s in syms]))
        # industry category from symbol index in provider.symbols (j % 3 -> A/B/C)
        ind = [["A", "B", "C"][prov.symbols.index(s) % 3] for s in syms]
        uniq = sorted(set(ind))
        X = np.column_stack([np.ones(len(syms))] + [np.array([1.0 if c == u else 0.0 for c in ind]) for u in uniq])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        score = y - X @ beta
        values = {s: float(score[i]) for i, s in enumerate(syms)}
    else:
        values = vals
    order = sorted(syms, key=lambda s: (values[s], s) if direction == "ascending" else (-values[s], s))
    return order[: min(top_n, len(order))]


def _first_selection(env: dict[str, Any], res: dict[str, Any], plan: dict[str, Any]) -> tuple[pl.DataFrame, Any, Any, list[str]]:
    rec = _exp_record(env, res, plan)
    orders = env["lineage"].get_content(rec["artifact_refs_lineage"]["orders"])
    first_date = orders["date"].min()
    sel = orders.filter((pl.col("date") == first_date) & (pl.col("side") == "BUY")).sort("rank")
    signal_date = sel["signal_date"].to_list()[0]
    return orders, first_date, signal_date, sel["symbol"].to_list()


# --------------------------------------------------------------- spec tests
def test_spec_v2_schema_defaults_strict_unknown_and_errors(synth_env):
    spec = synth_env["spec"]
    assert spec["apiVersion"] == "quantlab/v2" and spec["kind"] == "Research"
    # defaults expanded and visible
    assert spec["spec"]["portfolio"]["method"] == "top_n"
    assert spec["spec"]["execution"]["price"] == "next_open"
    assert spec["spec"]["resources"]["max_experiments"] == 10
    assert spec["spec"]["features"]["vol_20"]["ast"]["op"] == "rolling_std"
    # unknown top-level/spec/field keys rejected
    raw = mutation_spec(synth_env["provider"])
    raw["extra"] = 1
    with pytest.raises(ResearchSpecV2Error) as exc:
        validate_spec_v2(raw)
    assert "unknown key" in str(exc.value)
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["universe"]["not_a_field"] = 1
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw)
    # wrong type/range
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["portfolio"]["top_n"] = -5
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw)
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["execution"]["price"] = "close"
    with pytest.raises(ResearchSpecV2Error) as exc:
        validate_spec_v2(raw)
    assert exc.value.code == "UNSUPPORTED_CAPABILITY"
    # unknown benchmark -> UNSUPPORTED_CAPABILITY
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["benchmarks"] = ["not_a_benchmark"]
    with pytest.raises(ResearchSpecV2Error) as exc:
        validate_spec_v2(raw)
    assert exc.value.code == "UNSUPPORTED_CAPABILITY"
    # unknown expression function / field rejected; no eval/exec
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["features"]["vol_20"]["expr"] = "__import__('os').system('echo hi')"
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw)
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["features"]["vol_20"]["expr"] = "rolling_std(no_such_field, 20)"
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw)
    # PROSPECTIVE stage rejected without prospective protocol
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["research_stage"] = "PROSPECTIVE"
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw)
    # duplicate YAML keys rejected
    tmp = synth_env["tmp"] / "dup.yaml"
    tmp.write_text("apiVersion: quantlab/v2\nkind: Research\nkind: Research\n", encoding="utf-8")
    with pytest.raises(ResearchSpecV2Error) as exc:
        load_spec_v2(tmp)
    assert "duplicate key" in str(exc.value)


def test_compiler_plan_contract_parameter_bindings_and_unsupported(synth_env):
    store = synth_env["store"]
    spec = synth_env["spec"]
    p1 = compile_spec_v2(spec, store=store, lineage=synth_env["lineage"])
    p2 = compile_spec_v2(copy.deepcopy(spec), store=store, lineage=synth_env["lineage"])
    assert p1["plan_hash"] == p2["plan_hash"]
    for stage in ("parse", "schema_validation", "semantic_validation", "capability_resolution", "data_dependency_resolution", "experiment_expansion", "dag_construction", "execution_plan"):
        assert stage in p1["stages"]
    required_node_keys = {"node_id", "operator_id", "operator_version", "inputs", "outputs", "deps", "effective_params", "cache_key", "estimated_resources", "data_deps", "quality_requirements"}
    for node in p1["nodes"]:
        assert required_node_keys <= set(node)
    # DAG order: deps precede dependents
    pos = {nid: i for i, nid in enumerate(p1["order"])}
    for node in p1["nodes"]:
        for d in node["deps"]:
            assert pos[d] < pos[node["node_id"]]
    # parameter binding trace: config field -> consuming operator -> node
    bindings = {b["path"]: b for b in p1["parameter_bindings"]}
    assert bindings["spec.portfolio.top_n"]["consuming_operator"].startswith("top_n")
    assert bindings["spec.portfolio.top_n"]["consuming_node"] == "experiment.*"
    assert bindings["spec.costs.slippage_bps"]["consuming_operator"] == "slippage"
    assert bindings["spec.execution.lag_days"]["consuming_operator"].startswith("next_open_execution")
    assert bindings["spec.data.version"]["consuming_operator"] == "load_market_data"
    assert len(p1["parameter_bindings"]) > 40
    text = explain_plan(p1)
    assert "Compiler stages" in text and "Parameter binding trace" in text and "spec.portfolio.top_n" in text
    # unsupported portfolio weighting -> UNSUPPORTED_CAPABILITY at compile
    bad = apply_overrides(spec, {"portfolio": {"weighting": "risk_parity"}})
    with pytest.raises(Exception) as exc:
        compile_spec_v2(bad, store=store)
    assert getattr(exc.value, "code", None) == "UNSUPPORTED_CAPABILITY"
    # unsupported transformation operator
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["data"]["version"] = synth_env["dv"]
    raw["spec"]["transformations"] = [{"op": "magic_factor_op", "input": "vol_20", "output": "x"}]
    with pytest.raises(ResearchSpecV2Error) as exc2:
        validate_spec_v2(raw)
    assert exc2.value.code == "UNSUPPORTED_CAPABILITY"
    # unused feature definition -> invalid spec
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["data"]["version"] = synth_env["dv"]
    raw["spec"]["features"]["unused_feature"] = {"expr": "rolling_mean(close, 5)"}
    with pytest.raises(ResearchSpecV2Error) as exc3:
        compile_spec_v2(raw, store=store)
    assert "unused feature" in str(exc3.value)
    # data version mismatch
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["data"]["version"] = "dv_wrong"
    with pytest.raises(Exception) as exc4:
        compile_spec_v2(raw, store=store)
    assert getattr(exc4.value, "code", None) == "E_DATA_VERSION_MISMATCH"
    # budget errors + prioritize policy
    raw = mutation_spec(synth_env["provider"])
    raw["spec"]["data"]["version"] = synth_env["dv"]
    raw["spec"]["experiments"] = {
        "type": "one_factor_at_a_time",
        "baseline": {},
        "variations": [{"parameter": "portfolio.top_n", "values": [10, 20, 30, 40, 50]}],
        "periods": raw["spec"]["experiments"]["periods"],
        "max_experiments": 2,
    }
    with pytest.raises(ExperimentBudgetError) as exc5:
        compile_spec_v2(raw, store=store)
    assert exc5.value.code == "E_WORKFLOW_BUDGET_EXCEEDED"
    raw["spec"]["resources"]["budget_policy"] = "prioritize"
    raw["spec"]["experiments"]["max_experiments"] = 2
    p_budget = compile_spec_v2(raw, store=store)
    assert p_budget["experiment_plan"]["stats"]["n_unique"] == 5
    assert p_budget["experiment_plan"]["stats"]["n_planned_raw"] == 6
    assert p_budget["experiment_plan"]["stats"]["n_duplicates"] == 1
    assert len(p_budget["experiment_plan"]["unrun"]) == 3
    assert len(p_budget["experiment_plan"]["experiments"]) == 2


def test_operator_registry_completeness_and_availability():
    names = {o["name"] for o in ops.list_operators()}
    required = {
        "load_market_data", "load_adjusted_prices", "load_market_cap", "load_industry", "load_benchmark", "data_coverage", "data_audit",
        "filter_market", "filter_st", "filter_suspended", "filter_listing_age", "filter_liquidity", "filter_market_cap", "intersection",
        "lag", "delta", "pct_change", "rolling_mean", "rolling_std", "rolling_sum", "rolling_min", "rolling_max", "rolling_rank", "rolling_corr",
        "rolling_cov", "rolling_skew", "rolling_kurtosis", "exponential_mean",
        "rank", "percentile", "zscore", "winsorize", "normalize", "quantile_group", "group_rank", "neutralize", "residualize",
        "industry_neutralize", "market_cap_neutralize",
        "add", "subtract", "multiply", "divide", "log", "abs", "sign", "clip", "power", "negate", "conditional",
        "existing_factor", "equal_weight_factor", "rank_weight", "ic_weight", "icir_weight", "linear_regression", "ridge", "lasso",
        "elasticnet", "lightgbm",
        "top_n", "bottom_n", "quantile_select", "equal_weight", "inverse_volatility", "minimum_variance", "risk_parity",
        "mean_variance", "cost_aware_optimization", "turnover_constraint", "position_limit", "industry_constraint",
        "rebalance", "next_open_execution", "transaction_cost", "liquidity_constraint", "slippage", "market_impact", "delisting_settlement",
        "ic", "rank_ic", "icir", "hac_t", "annual_return", "sharpe", "sortino", "max_drawdown", "information_ratio", "turnover",
        "exposure", "attribution", "capacity", "rolling_metrics", "quantile_analysis", "matched_random", "multiple_testing",
        "walk_forward", "purge", "embargo", "sensitivity_analysis", "bootstrap", "permutation_test", "truncation_test", "bias_audit",
        "benchmark_audit", "quality_gate",
    }
    assert required <= names
    summary = ops.get_registry().summary()
    assert summary["n_unavailable"] > 0
    for o in ops.list_operators():
        if not o["available"]:
            assert o["unavailable_reason"]
    assert ops.describe_operator("rolling_std")["available"] is True
    assert ops.describe_operator("lightgbm")["available"] is False
    assert ops.describe_operator("risk_parity")["available"] is False
    assert len(ops.search_operators("rolling")) >= 10
    assert ops.operator_examples("rolling_std")


# --------------------------------------------------------- expression tests
def _fake_panel(n_days: int = 80, n_syms: int = 5) -> SimpleNamespace:
    rng = np.random.default_rng(7)
    closes = 10.0 + np.cumsum(rng.normal(0, 0.05, size=(n_days, n_syms)), axis=0)
    closes = np.maximum(closes, 1.0)
    opens = closes * (1.0 + 0.001 * np.sin(np.arange(n_days)[:, None] + np.arange(n_syms)[None, :]))
    vol = 1e6 + rng.uniform(0, 1e5, size=(n_days, n_syms))
    amount = closes * vol
    valid = np.ones((n_days, n_syms), dtype=bool)
    valid[10, 0] = False
    amount = np.where(valid, amount, 0.0)
    ind = np.tile(np.array([1, 2, 3, 1, 2], dtype=np.int16), (n_days, 1))
    return SimpleNamespace(
        n_days=n_days, n_syms=n_syms, symbols=[f"{i:06d}" for i in range(n_syms)],
        calendar=[f"2024-01-{i+1:02d}" for i in range(n_days)], adj_close=closes, close=closes.copy(),
        adj_open=opens, open=opens.copy(), high=np.maximum(opens, closes) + 0.01, low=np.minimum(opens, closes) - 0.01,
        amount=amount, volume=vol, valid=valid, tradable=valid.copy(), st_legacy=np.zeros_like(valid),
        st_bao=np.zeros_like(valid), st_known_legacy=np.ones(n_syms, dtype=bool), st_known_bao=np.ones(n_syms, dtype=bool),
        industry_code=ind.astype(np.int64), industry_labels=["", "A", "B", "C"], reference={}, list_date_ord=np.zeros(n_syms, dtype=np.int64),
        delist_date_ord=np.full(n_syms, 10**9, dtype=np.int64), exchange=["SZ"] * n_syms, board=["main"] * n_syms,
    )


def test_expression_parser_and_evaluator_semantics_and_truncation():
    examples = {
        "negate(pct_change(close, 20))": "negate",
        "negate(rolling_std(daily_return, 20))": "negate",
        "rolling_corr(daily_return, volume, 20)": "rolling_corr",
        "rolling_std(amount, 20)": "rolling_std",
        "rolling_mean(divide(abs(daily_return), amount), 20)": "rolling_mean",
        "neutralize(negate(pct_change(close, 20)), log(market_cap))": "neutralize",
    }
    for text, root in examples.items():
        ast = parse_expression(text)
        assert ast["op"] == root
        assert normalize_expression(text) == ast
        assert expression_deps(ast)["fields"]
    with pytest.raises(ExpressionError):
        parse_expression("rolling_std(close, 0)")
    with pytest.raises(ExpressionError):
        parse_expression("eval('1+1')")
    with pytest.raises(ExpressionError):
        parse_expression("rolling_std(close, window=20, 20)")
    with pytest.raises(ExpressionError):
        parse_expression("unknown_func(close)")
    assert expression_deps(parse_expression("rolling_std(daily_return, 20)"))["max_daily_lookback"] == 20
    assert expression_deps(parse_expression("pct_change(close, 5)"))["max_daily_lookback"] == 5
    # evaluator against numpy reference
    panel = _fake_panel(90, 4)
    ast = normalize_expression("rolling_std(daily_return, 20)")
    dense = evaluate_dense(ast, panel)
    close = np.where(panel.valid & (panel.adj_close > 0), panel.adj_close, np.nan)
    prev = np.vstack([np.full((1, 4), np.nan), close[:-1]])
    ret = np.where(prev > 0, close / prev - 1.0, np.nan)
    expected = np.full_like(ret, np.nan)
    for t in range(19, panel.n_days):
        for c in range(4):
            vals = ret[t - 19 : t + 1, c]
            vals = vals[np.isfinite(vals)]
            if len(vals) == 20:
                expected[t, c] = np.std(vals, ddof=1)
    assert np.allclose(dense, expected, equal_nan=True, atol=1e-12)
    # Amihud-style expression vs numpy reference
    ast2 = normalize_expression("multiply(rolling_mean(divide(abs(daily_return), amount), 20), 1000000000)")
    dense2 = evaluate_dense(ast2, panel)
    ratio = np.where((np.abs(ret) >= 0) & (np.where(panel.valid, panel.amount, 0.0) > 0), np.abs(ret) / np.where(panel.valid, panel.amount, np.nan), np.nan)
    exp2 = np.full_like(ratio, np.nan)
    for t in range(19, panel.n_days):
        for c in range(4):
            vals = ratio[t - 19 : t + 1, c]
            vals = vals[np.isfinite(vals)]
            if len(vals) == 20:
                exp2[t, c] = np.mean(vals) * 1e9
    assert np.allclose(dense2, exp2, equal_nan=True, atol=1e-6)
    # truncation invariance: appending future rows cannot change past values
    ast3 = normalize_expression("negate(pct_change(close, 5))")
    full = evaluate_dense(ast3, panel)
    cut = _fake_panel(90, 4)
    cut.n_days = 60
    for attr in ("adj_close", "close", "adj_open", "open", "high", "low", "amount", "volume", "valid", "tradable", "st_legacy", "st_bao", "industry_code"):
        setattr(cut, attr, getattr(cut, attr)[:60])
    cut.calendar = cut.calendar[:60]
    trunc = evaluate_dense(ast3, cut)
    assert np.allclose(full[:60], trunc, equal_nan=True, atol=0.0)


# ------------------------------------------------------- engine mutation tests
def test_parameter_mutation_suite(synth_env):
    env = synth_env
    store = env["store"]
    lin = env["lineage"]
    prov = env["provider"]
    base_spec = env["spec"]
    base_plan, base_res = _run(env, base_spec)
    base_eid = _exp_key(base_plan)
    base_exp_aid = base_res["artifact_ids"][base_eid]
    base_feat_aid = base_res["artifact_ids"]["feature.vol_20"]
    base_ic_aid = base_res["artifact_ids"]["analytics.ic.vol_20"]
    base_trunc_aid = base_res["artifact_ids"]["validation.truncation_test"]
    base_rec = _exp_record(env, base_res, base_plan)
    base_orders, base_first_date, base_signal_date, base_sel = _first_selection(env, base_res, base_plan)
    assert base_sel == _expected_selection(prov, base_signal_date, top_n=30, window=20, direction="ascending")
    assert len(base_sel) == 30

    # ---------- config mutations and cache/causal expectations
    cases = {
        "top_n": {"portfolio": {"top_n": 50}},
        "window": {"features": {"vol_20": {"expr": "rolling_std(daily_return, 60)"}}},
        "capital": {"execution": {"initial_capital": 10_000_000.0}},
        "rebalance": {"portfolio": {"rebalance": "monthly"}},
        "cost": {"costs": {"cost_multiplier": 2.0}},
        "direction": {"signals": {"primary": {"direction": "descending"}}},
        "neutralization": {
            "transformations": [{"op": "neutralize", "input": "vol_20", "controls": ["industry"], "include_industry": True, "output": "vol_20_industry"}],
            "signals": {"primary": {"feature": "vol_20_industry", "direction": "ascending"}},
        },
        "market": {"universe": {"markets": ["SZ"]}},
        "min_listing_days": {"universe": {"min_listing_days": 500}},
        "lag": {"execution": {"lag_days": 2}},
        "benchmark": {"benchmarks": ["theoretical_equal_weight", "csi300"]},
        "report_style": {"reporting": {"title": "Mutation report style title"}},
    }
    results: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = {}
    for name, ov in cases.items():
        mut_spec = apply_overrides(base_spec, ov)
        assert spec_hash(mut_spec) != spec_hash(base_spec), name
        plan = compile_spec_v2(mut_spec, store=store, lineage=lin)
        assert plan["plan_hash"] != base_plan["plan_hash"], name
        res = execute_plan(store, plan, lineage=lin)
        assert res["status"] == "COMPLETED", (name, res.get("error"))
        results[name] = (mut_spec, plan, res)
        eid = _exp_key(plan)
        rec = _exp_record(env, res, plan)
        if name == "benchmark":
            assert res["artifact_ids"][eid] == base_exp_aid  # benchmark change never reruns backtest
            assert rec["metrics"]["cumulative_return"] == base_rec["metrics"]["cumulative_return"]
            assert rec["config_hash"] == base_rec["config_hash"]
            assert "benchmark.csi300.1" in res["artifact_ids"]
            assert res["artifact_ids"]["report"] != base_res["artifact_ids"]["report"]
        elif name == "report_style":
            assert res["artifact_ids"][eid] == base_exp_aid
            assert res["artifact_ids"]["analytics.ic.vol_20"] == base_ic_aid
            assert res["artifact_ids"]["validation.truncation_test"] == base_trunc_aid
            assert res["artifact_ids"]["report"] != base_res["artifact_ids"]["report"]
            assert res["nodes_computed"] <= 2
            payload = lin.get_content(res["artifact_ids"]["report"])
            assert payload["title"] == "Mutation report style title"
        else:
            assert res["artifact_ids"][eid] != base_exp_aid, name
            if name not in ("window", "neutralization"):
                assert rec["config_hash"] != base_rec["config_hash"], name
            if name == "window":
                assert res["artifact_ids"]["feature.vol_20"] != base_feat_aid
                assert res["artifact_ids"]["analytics.ic.vol_20"] != base_ic_aid  # downstream invalidated
            else:
                assert res["artifact_ids"]["feature.vol_20"] == base_feat_aid, name  # feature reused
            if name == "cost":
                assert res["artifact_ids"]["analytics.ic.vol_20"] == base_ic_aid  # analytics independent of costs

    # top_n 30 -> 50
    _, p, r = results["top_n"]
    _, _, sig, sel50 = _first_selection(env, r, p)
    assert len(sel50) == 50
    assert sel50 == _expected_selection(prov, sig, top_n=50) and sel50 != base_sel
    # window 20 -> 60
    _, p, r = results["window"]
    _, _, sig, selw = _first_selection(env, r, p)
    assert selw == _expected_selection(prov, sig, window=60)
    assert selw != base_sel
    # direction ascending -> descending
    _, p, r = results["direction"]
    _, _, sig, seld = _first_selection(env, r, p)
    assert seld == _expected_selection(prov, sig, direction="descending") and seld != base_sel
    # neutralization none -> industry
    _, p, r = results["neutralization"]
    _, _, sig, seln = _first_selection(env, r, p)
    assert seln == _expected_selection(prov, sig, industry_neutral=True)
    # market SH+SZ -> SZ
    _, p, r = results["market"]
    _, _, sig, selsz = _first_selection(env, r, p)
    assert all(prov.exchanges[s] == "SZ" for s in selsz)
    assert selsz == _expected_selection(prov, sig, top_n=30, markets=("SZ",))
    # min_listing_days 250 -> 500: later eligibility and fewer names early
    _, p, r = results["min_listing_days"]
    orders500, first500, sig500, sel500 = _first_selection(env, r, p)
    assert sel500 == _expected_selection(prov, sig500, top_n=30, min_listing_days=500)
    assert first500 >= prov.dates[498]
    assert first500 > base_first_date
    # capital 1M -> 10M: same names, ~10x notional
    _, p, r = results["capital"]
    orders_cap, _, _, sel_cap = _first_selection(env, r, p)
    assert sel_cap == base_sel
    base_first = base_orders.filter((pl.col("date") == base_first_date) & (pl.col("side") == "BUY"))
    cap_first = orders_cap.filter((pl.col("date") == orders_cap["date"].min()) & (pl.col("side") == "BUY"))
    ratio = float(cap_first["notional"].sum()) / float(base_first["notional"].sum())
    assert 8.5 < ratio < 10.5, ratio
    # rebalance weekly -> monthly: fewer rebalance dates, first rebalance unchanged
    _, p, r = results["rebalance"]
    orders_m, first_m, _, sel_m = _first_selection(env, r, p)
    assert first_m == base_first_date and sel_m == base_sel
    assert orders_m["date"].n_unique() < base_orders["date"].n_unique() / 2
    # cost 1x -> 2x: higher costs, lower final NAV, same feature artifact
    rec_cost = _exp_record(env, results["cost"][2], results["cost"][1])
    assert rec_cost["metrics"]["total_costs"] > base_rec["metrics"]["total_costs"] * 1.5
    assert rec_cost["metrics"]["final_nav"] < base_rec["metrics"]["final_nav"]
    # execution lag 1 -> 2: fills shift by exactly one trading day and use that day's open
    _, p, r = results["lag"]
    orders_l, first_l, sig_l, sel_l = _first_selection(env, r, p)
    base_idx = prov.dates.index(base_first_date)
    assert first_l == prov.dates[base_idx + 1]
    assert sig_l == base_signal_date
    assert sel_l == base_sel
    first_l_rows = orders_l.filter((pl.col("date") == first_l) & (pl.col("side") == "BUY"))
    for row in first_l_rows.head(5).to_dicts():
        exp_open = prov.opens[row["symbol"]][prov.dates.index(first_l)]
        assert abs(float(row["open_price"]) - exp_open) < 1e-9

    # ---------- seed mutation (dedicated): strategy deterministic, random benchmark varies
    raw_seed = copy.deepcopy(mutation_spec(prov))
    raw_seed["spec"]["data"]["version"] = env["dv"]
    raw_seed["spec"]["benchmarks"] = ["theoretical_equal_weight", {"name": "random_top_n", "top_n": 30, "seed": 0}]
    seed_base = validate_spec_v2(raw_seed)
    pb, rb = _run(env, seed_base)
    rec_b = _exp_record(env, rb, pb)
    mut_seed = apply_overrides(seed_base, {
        "resources": {"random_seed": 42},
        "benchmarks": ["theoretical_equal_weight", {"name": "random_top_n", "top_n": 30, "seed": 42}],
    })
    ps, rs = _run(env, mut_seed)
    rec_s = _exp_record(env, rs, ps)
    assert spec_hash(mut_seed) != spec_hash(seed_base)
    assert ps["plan_hash"] != pb["plan_hash"]
    assert rs["artifact_ids"][_exp_key(ps)] != rb["artifact_ids"][_exp_key(pb)]  # seed invalidates experiment cache
    assert rec_s["metrics"]["cumulative_return"] == rec_b["metrics"]["cumulative_return"]  # deterministic strategy unchanged
    assert rec_s["metrics"]["final_nav"] == rec_b["metrics"]["final_nav"]
    rbench_b = _exp_record_bench(env, rb)
    rbench_s = _exp_record_bench(env, rs)
    assert rbench_b["periods"]["full"]["metrics"]["cumulative_return"] != rbench_s["periods"]["full"]["metrics"]["cumulative_return"]

    # ---------- independent accounting / fees / fill / NAV check for baseline
    _independent_accounting_check(env, base_res, base_plan)


def _exp_record_bench(env: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    nodes = [k for k in res["artifact_ids"] if k.startswith("benchmark.random_top_n")]
    assert nodes
    return env["lineage"].get_content(res["artifact_ids"][nodes[0]])


def _independent_accounting_check(env: dict[str, Any], res: dict[str, Any], plan: dict[str, Any]) -> None:
    prov = env["provider"]
    lin = env["lineage"]
    rec = _exp_record(env, res, plan)
    trades = lin.get_content(rec["artifact_refs_lineage"]["trades"])
    daily = lin.get_content(rec["artifact_refs_lineage"]["daily"])
    cash = 1_000_000.0
    shares: dict[str, int] = {}
    for row in trades.to_dicts():
        notional = float(row["notional"])
        fees = float(row["commission"]) + float(row["stamp_duty"]) + float(row["transfer_fee"])
        if row["side"] == "BUY":
            cash -= notional + fees
            assert abs(float(row["commission"]) - max(5.0, notional * 0.0003)) < 0.05
            assert float(row["stamp_duty"]) == 0.0
            exp_exec = float(row["open_price"]) * (1.0 + 0.0005)
        else:
            cash += notional - fees
            rate = 0.001 if row["date"].isoformat() < "2023-08-28" else 0.0005
            assert abs(float(row["stamp_duty"]) - notional * rate) < 0.05
            exp_exec = float(row["open_price"]) * (1.0 - 0.0005)
        assert abs(float(row["exec_price"]) - exp_exec) < 1e-6
        assert abs(float(row["transfer_fee"]) - notional * 0.00001) < 0.05
        assert abs(float(row["slippage_cost"]) - abs(notional - float(row["shares"]) * float(row["open_price"]))) < 0.05
        assert abs(cash - float(row["cash_after"])) < 0.1, (cash, row["cash_after"])
        shares[str(row["symbol"])] = int(row["shares_after"])
    last_date = daily["date"].to_list()[-1]
    last_nav_engine = float(daily["nav"].to_list()[-1])
    pos_val = 0.0
    for sym, sh in shares.items():
        if sh > 0:
            pos_val += sh * float(prov.closes[sym][prov.dates.index(last_date)])
    nav_ind = cash + pos_val
    assert abs(nav_ind - last_nav_engine) < 0.5, (nav_ind, last_nav_engine)


# ------------------------------------------------- matched random tests
def test_matched_random_deterministic_vs_randomized_diagnostics():
    rng = np.random.default_rng(0)
    n_dates, n_syms = 3, 60
    target = rng.normal(size=(n_dates, n_syms))
    cap = rng.normal(size=(n_dates, n_syms))
    elig = np.ones((n_dates, n_syms), dtype=bool)
    dates = ["2024-01-05", "2024-01-12", "2024-01-19"]
    syms = [f"{i:06d}" for i in range(n_syms)]
    det0 = run_matched_random(target, {"market_cap": cap}, elig, dates, mode="deterministic_nearest_match", top_n=10, max_distance=0.5, seed=0, symbols=syms)
    det1 = run_matched_random(target, {"market_cap": cap}, elig, dates, mode="deterministic_nearest_match", top_n=10, max_distance=0.5, seed=1, symbols=syms)
    assert det0["selections"] == det1["selections"]  # deterministic nearest ignores seed
    assert det0["seed"] is None and det0["seed_recorded"] == 0
    r0a = run_matched_random(target, {"market_cap": cap}, elig, dates, mode="randomized_matched_sampling", top_n=10, max_distance=0.5, seed=0, symbols=syms)
    r0b = run_matched_random(target, {"market_cap": cap}, elig, dates, mode="randomized_matched_sampling", top_n=10, max_distance=0.5, seed=0, symbols=syms)
    r1 = run_matched_random(target, {"market_cap": cap}, elig, dates, mode="randomized_matched_sampling", top_n=10, max_distance=0.5, seed=1, symbols=syms)
    assert r0a["selections"] == r0b["selections"]  # same seed reproducible
    assert r0a["selections"] != r1["selections"]  # different seed valid variation
    assert r0a["seed"] == 0 and r1["seed"] == 1
    agg = r0a["diagnostics"]["aggregate"]
    assert agg["matched"] == agg["n_targets"]
    assert agg["match_rate"] == 1.0
    assert agg["total_effective_independent_draws"] > 0
    assert agg["total_unique_selected"] == agg["matched"]  # no duplicate picks
    assert agg["mean_date_match_error_mean"] is not None and agg["mean_date_match_error_mean"] <= 0.5
    assert agg["mean_candidate_pool_size"] >= 40
    ov = jaccard_overlap(r0a["selections"], r1["selections"])
    assert ov["identical_day_share"] == 0.0 and 0.0 <= ov["mean_jaccard"] < 1.0
    # deterministic nearest seed overlap with random is not identical
    ov2 = jaccard_overlap(det0["selections"], r0a["selections"])
    assert ov2["identical_day_share"] == 0.0
    # unmatched handling: empty eligibility -> no selections, unmatched targets recorded
    none = run_matched_random(target, {"market_cap": cap}, np.zeros_like(elig), dates, mode="randomized_matched_sampling", top_n=10, seed=0, symbols=syms)
    assert none["diagnostics"]["aggregate"]["matched"] == 0
    assert none["diagnostics"]["aggregate"]["unmatched"] == 0  # no targets when universe empty
    assert none["selections"] == {d: [] for d in dates}


# --------------------------------------------- lineage / reproduce / errors
def test_lineage_cache_invalidation_corruption_and_reproduce_classes(fresh_env):
    env = fresh_env
    store = env["store"]
    lin = env["lineage"]
    spec = env["spec"]
    rid = spec["metadata"]["id"]
    reg = ereg.register_spec(store, spec)
    assert reg["created"] is True and reg["immutable"] is True
    assert ereg.register_spec(store, spec)["created"] is False
    # changed spec without parent/reason rejected; with parent/reason creates v2
    changed = copy.deepcopy(spec)
    changed["metadata"]["name"] = "Changed synthetic name"
    with pytest.raises(ereg.RegistryError) as exc:
        ereg.register_spec(store, changed)
    assert exc.value.code == "E_SPEC_IMMUTABLE"
    reg2 = ereg.register_spec(store, changed, parent_version=1, change_reason="name change")
    assert reg2["version"] == 2 and reg2["created"] is True
    # run v1
    res = ereg.run_registered(store, rid, version=1)
    assert res["status"] == "COMPLETED"
    st = ereg.research_status(store, rid, version=1)
    assert st["status"] == "COMPLETED" and st["latest_run"]["status"] == "COMPLETED"
    # artifact lineage + verify
    exp_aid = res["artifact_ids"][next(k for k in res["artifact_ids"] if k.startswith("experiment."))]
    graph = lin.lineage(exp_aid)
    assert graph["n_nodes"] >= 6 and graph["n_edges"] >= 5
    kinds = {n["kind"] for n in graph["nodes"] if "kind" in n}
    assert "feature_matrix" in kinds and "experiment_daily" in kinds
    for n in graph["nodes"]:
        rec = lin.get_record(n["artifact_id"])
        assert rec["content_hash"] and rec["producer_operator"] and rec["schema_version"]
    vr = lin.verify_all()
    assert vr["ok"] is True and vr["n_artifacts"] >= 6
    # reproduce modes
    rcache = ereg.reproduce_research(store, rid, version=1, mode="cache_verification")
    assert rcache["classification"] == "IDENTICAL", rcache
    assert rcache["nodes_computed"] == 0
    assert rcache["baseline_report_unchanged"] is True
    rrep = ereg.reproduce_research(store, rid, version=1, mode="report")
    assert rrep["classification"] == "IDENTICAL"
    rfull = ereg.reproduce_research(store, rid, version=1, mode="full")
    assert rfull["classification"] == "IDENTICAL", rfull
    assert Path(rfull["reproduced_dir"]).resolve() != (Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid).resolve()
    assert rfull["nodes_computed"] > 0
    # corrupt a feature artifact file -> detect CORRUPTED, cache invalidates, recompute recovers
    feat_aid = res["artifact_ids"]["feature.vol_20"]
    feat_rec = lin.get_record(feat_aid)
    Path(feat_rec["path"]).write_bytes(b"corrupted-bytes")
    assert lin.verify_artifact(feat_aid)["status"] == "CORRUPTED"
    assert lin.lookup_node(_find_cache_key_for_artifact(lin, feat_aid)) is None
    res2 = ereg.run_registered(store, rid, version=1)
    assert res2["status"] == "COMPLETED"
    assert lin.verify_all()["ok"] is True
    # missing artifact -> MISSING_ARTIFACT classification; failed/invalid cases
    report_json = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "report" / "report.json"
    report_json.unlink()
    v = ereg.verify_baseline(store, rid, version=1)
    assert v["ok"] is False and v["classification"] == "MISSING_ARTIFACT"
    rm = ereg.reproduce_research(store, rid, version=1, mode="cache_verification")
    assert rm["classification"] == "MISSING_ARTIFACT" and rm["identical"] is False
    # INVALID: tamper plan hash in stored run_summary/plan; FAILED: run status failed
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid
    (out_dir / "report").mkdir(parents=True, exist_ok=True)
    (out_dir / "report" / "report.json").write_text("{}", encoding="utf-8")
    rs = json.loads((out_dir / "run_summary.json").read_text())
    rs["plan_hash"] = "0000000000000000"
    (out_dir / "run_summary.json").write_text(json.dumps(rs), encoding="utf-8")
    vinv = ereg.verify_baseline(store, rid, version=1)
    assert vinv["classification"] == "INVALID"
    rs["plan_hash"] = json.loads((out_dir / "plan.json").read_text())["plan_hash"]
    rs["status"] = "FAILED"
    rs["error"] = "simulated failure"
    (out_dir / "run_summary.json").write_text(json.dumps(rs), encoding="utf-8")
    vfail = ereg.verify_baseline(store, rid, version=1)
    assert vfail["classification"] == "FAILED"


def _find_cache_key_for_artifact(lin: LineageStore, artifact_id: str) -> str:
    con = sqlite3.connect(str(lin.db_path))
    row = con.execute("SELECT cache_key FROM cache_entries WHERE artifact_id = ?", (artifact_id,)).fetchone()
    con.close()
    assert row is not None
    return str(row[0])


def test_anti_lookahead_truncation_validation_and_determinism(synth_env):
    env = synth_env
    plan, res = _run(env, env["spec"])
    tr = env["lineage"].get_content(res["artifact_ids"]["validation.truncation_test"])
    assert tr["passed"] is True
    assert tr["features"]["vol_20"]["max_abs_diff"] <= tr["tolerance"]
    # same spec+code+data -> identical metrics on repeated cache replay
    plan2, res2 = _run(env, env["spec"])
    rec1 = _exp_record(env, res, plan)
    rec2 = _exp_record(env, res2, plan2)
    assert rec1["metrics"] == rec2["metrics"]
    assert rec1["nav_values"] == rec2["nav_values"]
    assert plan["plan_hash"] == plan2["plan_hash"]
    assert res["artifact_ids"]["feature.vol_20"] == res2["artifact_ids"]["feature.vol_20"]
    # report regeneration byte-identical
    out_dir = Path(env["store"].settings.artifacts_dir) / "research" / "phase4_1" / env["spec"]["metadata"]["id"]
    before = (out_dir / "report" / "report.json").read_bytes()
    from quantlab.engine.report import write_v2_report

    payload = json.loads(before)
    write_v2_report(payload, env["tmp"] / "regen_report", formats=["html", "markdown", "json"])
    assert (env["tmp"] / "regen_report" / "report.json").read_bytes() == before
    # report payload wiring: benchmarks non-null, no false failed/MISSING entries
    assert payload["headline_metrics"]["theoretical_ew_cumulative_return"] is not None
    assert payload["benchmark_validity"]["theoretical_equal_weight"]["full"] is not None
    assert payload["failed_experiments"] == []
    rows = payload["nav_series"]["table"]["rows"]
    assert len(rows) == 1 and all("MISSING" not in r for r in rows)
    assert payload["nav_series"]["table"]["rows"][0][0] == "baseline"


def test_multiperiod_report_and_universe_period_cache_invalidation(synth_env):
    env = synth_env
    spec = copy.deepcopy(env["spec"])
    dates = env["provider"].dates
    # add transformation + two periods
    spec = apply_overrides(spec, {
        "transformations": [{"op": "neutralize", "input": "vol_20", "controls": ["industry"], "include_industry": True, "output": "vol_20_ind"}],
        "signals": {"primary": {"feature": "vol_20_ind", "direction": "ascending"}},
    })
    base_spec = copy.deepcopy(spec)
    base_spec["spec"]["experiments"]["periods"] = [
        {"name": "full", "start": dates[300].isoformat(), "end": dates[-1].isoformat()},
        {"name": "aligned", "start": dates[400].isoformat(), "end": dates[-1].isoformat()},
    ]
    base_norm = validate_spec_v2(base_spec)
    plan, res = _run(env, base_norm)
    rep = env["lineage"].get_content(res["artifact_ids"]["report"])
    assert rep["failed_experiments"] == []
    rows = rep["nav_series"]["table"]["rows"]
    assert len(rows) == 2 and all("MISSING" not in r for r in rows)
    assert {r[1] for r in rows} == {"full", "aligned"}
    assert rep["headline_metrics"]["theoretical_ew_cumulative_return"] is not None
    transform_node = next(n for n in plan["nodes"] if n["node_id"] == "transform.vol_20_ind")
    ic_node = next(n for n in plan["nodes"] if n["node_id"] == "analytics.ic.vol_20_ind")
    # universe change must invalidate transform and analytics cache keys
    mut_univ = apply_overrides(base_norm, {"universe": {"min_price": 5.0}})
    plan_u = compile_spec_v2(mut_univ, store=env["store"], lineage=env["lineage"])
    tun_u = next(n for n in plan_u["nodes"] if n["node_id"] == "transform.vol_20_ind")
    ic_u = next(n for n in plan_u["nodes"] if n["node_id"] == "analytics.ic.vol_20_ind")
    assert tun_u["cache_key"] != transform_node["cache_key"]
    assert ic_u["cache_key"] != ic_node["cache_key"]
    # period list change must invalidate analytics cache key (and transform key)
    mut_periods = copy.deepcopy(base_norm)
    mut_periods["spec"]["experiments"]["periods"] = [base_norm["spec"]["experiments"]["periods"][0]]
    plan_p = compile_spec_v2(mut_periods, store=env["store"], lineage=env["lineage"])
    ic_p = next(n for n in plan_p["nodes"] if n["node_id"] == "analytics.ic.vol_20_ind")
    assert ic_p["cache_key"] != ic_node["cache_key"]
    # compare-records classification helper: exact/numeric/different
    from quantlab.engine.registry import _compare_records

    a = {"e": {"status": "ok", "metrics": {"x": 1.0}, "nav_values": [1.0, 1.1], "config_hash": "c", "yearly_returns": {}}}
    b = copy.deepcopy(a)
    assert _compare_records(a, b)["exact"] is True
    c = copy.deepcopy(a)
    c["e"]["metrics"]["x"] = 1.0 + 1e-10
    cmp = _compare_records(a, c)
    assert cmp["exact"] is False and cmp["within"] is True
    d = copy.deepcopy(a)
    d["e"]["metrics"]["x"] = 2.0
    cmp2 = _compare_records(a, d)
    assert cmp2["within"] is False and cmp2["diffs"]
    # additive metric fields present only in reproduced record are noted, not DIFFERENT
    e = copy.deepcopy(a)
    e["e"]["metrics"]["y_new"] = 3.0
    cmp3 = _compare_records(a, e)
    assert cmp3["exact"] is False and cmp3["within"] is True and not cmp3["diffs"]
    assert cmp3["additive_fields"][0]["path"] == "e.metrics.y_new"
    # a baseline metric missing from reproduction is still a real difference
    f = copy.deepcopy(a)
    f["e"]["metrics"].pop("x")
    cmp4 = _compare_records(a, f)
    assert cmp4["within"] is False and cmp4["diffs"]


def test_concurrent_independent_runs_and_cache_keys(tmp_path: Path):
    def one(idx: int) -> dict[str, Any]:
        d = tmp_path / f"worker{idx}"
        store = DataStore(Settings(data_dir=d / "data", artifacts_dir=d / "artifacts"))
        store.init()
        prov = seed_mutation_store(store)
        dv = store.compute_data_version(record=False)
        raw = mutation_spec(prov)
        raw["spec"]["data"]["version"] = dv
        spec = validate_spec_v2(raw)
        env = {"store": store, "lineage": LineageStore(store), "provider": prov, "spec": spec, "dv": dv, "tmp": d}
        plan, res = _run(env, spec)
        rec = _exp_record(env, res, plan)
        return {"plan_hash": plan["plan_hash"], "metrics": rec["metrics"], "nav": rec["nav_values"]}
    with ThreadPoolExecutor(max_workers=2) as ex:
        a, b = list(ex.map(one, [0, 1]))
    assert a["plan_hash"] == b["plan_hash"]
    assert a["metrics"] == b["metrics"]
    assert a["nav"] == b["nav"]
    # cache key component sensitivity
    base = cache_key(node_type="feature", operator_id="op", effective_params={"x": 1}, input_artifact_ids=["a"], data_version="dv1", code_fingerprint="c1", seed=0)
    assert base != cache_key(node_type="feature", operator_id="op", effective_params={"x": 2}, input_artifact_ids=["a"], data_version="dv1", code_fingerprint="c1", seed=0)
    assert base != cache_key(node_type="feature", operator_id="op", effective_params={"x": 1}, input_artifact_ids=["b"], data_version="dv1", code_fingerprint="c1", seed=0)
    assert base != cache_key(node_type="feature", operator_id="op", effective_params={"x": 1}, input_artifact_ids=["a"], data_version="dv2", code_fingerprint="c1", seed=0)
    assert base != cache_key(node_type="feature", operator_id="op", effective_params={"x": 1}, input_artifact_ids=["a"], data_version="dv1", code_fingerprint="c2", seed=0)
    assert base != cache_key(node_type="feature", operator_id="op", effective_params={"x": 1}, input_artifact_ids=["a"], data_version="dv1", code_fingerprint="c1", seed=1)
    assert component_code_fingerprint("report") != component_code_fingerprint("engine")
