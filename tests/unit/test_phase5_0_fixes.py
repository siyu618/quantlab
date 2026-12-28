"""Phase 5.0 trust-fix tests (synthetic TEST DATA only, offline).

Covers: real quality-gate evidence propagation (delisting/tradability/
reproducibility), fault injection, effective-universe cross-section transforms
and cache/lineage keys, composed factor expressions (type/cycle/undefined/
time-dependency/reuse/provenance/truncation), multi-period benchmark
cross-validation, matched-random seed naming, and report wiring.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from quantlab.agent import quality_gate as qg
from quantlab.config import Settings
from quantlab.engine.compiler import compile_spec_v2
from quantlab.engine.executor import ResearchExecutor, execute_plan
from quantlab.engine.expressions import (
    ExpressionError,
    expression_deps,
    feature_dependency_order,
    normalize_expression,
    parse_expression,
)
from quantlab.engine.lineage import LineageStore
from quantlab.engine.spec_v2 import (
    ResearchSpecV2Error,
    validate_spec_v2,
)
from quantlab.storage.store import DataStore
from tests.phase41_helpers import MutationSyntheticProvider, mutation_spec, seed_mutation_store


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("phase50_synth")
    store = DataStore(Settings(data_dir=tmp / "data", artifacts_dir=tmp / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    spec = validate_spec_v2(raw)
    return {"store": store, "lineage": LineageStore(store), "provider": provider, "spec": spec, "dv": dv, "tmp": tmp}


def _run(env: dict[str, Any], spec: dict[str, Any], *, force: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = compile_spec_v2(spec, store=env["store"], lineage=env["lineage"])
    res = execute_plan(env["store"], plan, lineage=env["lineage"], force=force)
    assert res["status"] == "COMPLETED", res.get("error")
    return plan, res


def _exp_record(env: dict[str, Any], res: dict[str, Any], plan: dict[str, Any], variant: str | None = None) -> dict[str, Any]:
    entry = None
    for e in plan["experiment_plan"]["experiments"]:
        if variant is None:
            if e["source"] == "baseline":
                entry = e
                break
        elif e["name"] == variant:
            entry = e
            break
    assert entry is not None, variant
    aid = res["artifact_ids"][f"experiment.{entry['experiment_id']}"]
    return env["lineage"].get_content(aid)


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


# --------------------------------------------------------- composed features
def test_composed_feature_validation_cycle_undefined_and_provenance():
    # string expression with feature references
    ast = parse_expression("negate(ret_20)", feature_names={"ret_20"})
    assert ast["op"] == "negate" and ast["args"][0] == {"op": "feature_ref", "name": "ret_20"}
    assert expression_deps(ast)["feature_refs"] == ["ret_20"]
    # structured form
    ast2 = normalize_expression({"op": "neutralize", "inputs": [{"feature": "reversal_20"}, {"op": "field", "name": "log_market_cap"}]}, feature_names={"reversal_20"})
    assert ast2["op"] == "neutralize"
    assert ast2["args"][0] == {"op": "feature_ref", "name": "reversal_20"}
    # undefined feature reference fails explicitly
    with pytest.raises(ExpressionError) as exc:
        parse_expression("negate(not_defined)", feature_names={"ret_20"})
    assert "unknown field/function/feature" in str(exc.value)
    with pytest.raises(ExpressionError) as exc2:
        normalize_expression({"op": "feature_ref", "name": "nope"}, feature_names={"ret_20"})
    assert getattr(exc2.value, "code", "") == "E_UNDEFINED_FEATURE"
    # cycle detection
    with pytest.raises(ExpressionError) as exc3:
        feature_dependency_order({
            "a": parse_expression("negate(b)", feature_names={"a", "b"}),
            "b": parse_expression("negate(a)", feature_names={"a", "b"}),
        })
    assert "cyclic" in str(exc3.value)

    # spec-level: composed features, order-independent, provenance + time dependency
    provider = MutationSyntheticProvider()
    raw = mutation_spec(provider)
    raw["spec"]["features"] = {
        "residual_reversal": {"expr": "neutralize(reversal_20, size, min_names=10)"},
        "reversal_20": {"expr": "negate(ret_20)"},
        "ret_20": {"expr": "pct_change(close, 20)"},
        "size": {"expr": "rolling_mean(amount, 10)"},
        "reversal_dup": {"expr": "negate(ret_20)"},
    }
    raw["spec"]["signals"] = {"primary": {"feature": "residual_reversal", "direction": "ascending"}}
    raw["spec"]["transformations"] = []
    spec = validate_spec_v2(raw)
    feats = spec["spec"]["features"]
    assert feats["ret_20"]["provenance"]["fields"] == ["close"]
    assert set(feats["reversal_20"]["referenced_features"]) == {"ret_20"}
    assert feats["reversal_20"]["provenance"]["features"] == ["ret_20"]
    assert feats["reversal_20"]["time_dependency"]["uses_future_data"] is False
    assert feats["reversal_20"]["time_dependency"]["available_at"] == "close of day t"
    assert "ret_20" in feats["residual_reversal"]["provenance"]["features"]
    assert "size" in feats["residual_reversal"]["provenance"]["features"]
    assert feats["reversal_20"]["expression_hash"] == feats["reversal_dup"]["expression_hash"]
    assert feats["residual_reversal"]["expanded_expression"].startswith("neutralize(")
    assert "close" in feats["residual_reversal"]["provenance"]["fields"]

    # cycle / undefined feature references rejected at spec validation
    raw_cycle = copy.deepcopy(raw)
    raw_cycle["spec"]["features"] = {
        "a": {"expr": "negate(b)"},
        "b": {"expr": "negate(a)"},
    }
    raw_cycle["spec"]["signals"] = {"primary": {"feature": "a", "direction": "ascending"}}
    with pytest.raises(ResearchSpecV2Error) as exc4:
        validate_spec_v2(raw_cycle)
    assert "cyclic" in str(exc4.value)
    raw_undef = copy.deepcopy(raw)
    raw_undef["spec"]["features"] = {"a": {"expr": "negate(missing_feat)"}}
    raw_undef["spec"]["signals"] = {"primary": {"feature": "a", "direction": "ascending"}}
    with pytest.raises(ResearchSpecV2Error) as exc5:
        validate_spec_v2(raw_undef)
    assert "unknown field/function/feature" in str(exc5.value)
    # feature name collision with a built-in field rejected
    raw_collide = copy.deepcopy(raw)
    raw_collide["spec"]["features"] = {"close": {"expr": "pct_change(close, 5)"}}
    raw_collide["spec"]["signals"] = {"primary": {"feature": "close", "direction": "ascending"}}
    with pytest.raises(ResearchSpecV2Error):
        validate_spec_v2(raw_collide)


def _simple_env(tmp_path: Path) -> dict[str, Any]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    return {"store": store, "lineage": LineageStore(store), "provider": provider, "dv": dv, "tmp": tmp_path}


def test_composed_features_evaluate_reuse_and_truncation(tmp_path: Path):
    env = _simple_env(tmp_path)
    raw = mutation_spec(env["provider"])
    raw["spec"]["data"]["version"] = env["dv"]
    raw["spec"]["features"] = {
        "ret_20": {"expr": "pct_change(close, 20)"},
        "reversal_20": {"expr": "negate(ret_20)"},
        "size": {"expr": "rolling_mean(amount, 10)"},
        "residual_reversal": {"expr": "neutralize(reversal_20, size, min_names=10)"},
        "reversal_dup": {"expr": "negate(ret_20)"},
    }
    raw["spec"]["signals"] = {
        "primary": {"feature": "residual_reversal", "direction": "ascending"},
        "secondary": {"feature": "reversal_dup", "direction": "ascending"},
    }
    raw["spec"]["transformations"] = []
    spec = validate_spec_v2(raw)
    plan, res = _run(env, spec)
    # all feature artifacts exist; source AST retains refs, provenance recorded
    for name in raw["spec"]["features"]:
        assert f"feature.{name}" in res["artifact_ids"]
        node = next(n for n in plan["nodes"] if n["node_id"] == f"feature.{name}")
        assert node["effective_params"]["provenance"]["fields"]
        assert node["effective_params"]["time_dependency"]["uses_future_data"] is False
    # value equality against an independent numpy reference on the synthetic panel
    from quantlab.experiments.low_liquidity_research import load_research_panel
    from quantlab.timeutil import parse_date

    prov = env["provider"]
    panel_obj = load_research_panel(
        env["store"], start_date=parse_date(spec["spec"]["data"]["start"]),
        end_date=parse_date(spec["spec"]["data"]["end"]), warmup_calendar_days=int(spec["spec"]["data"]["warmup_days"]),
        label_buffer_days=45, float_shares_overlay=None,
    )
    n_days, n_syms = panel_obj.n_days, panel_obj.n_syms
    close = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    for j, sym in enumerate(panel_obj.symbols):
        if sym in prov.closes:
            list_idx = prov.dates.index(prov.list_dates[sym]) if prov.list_dates[sym] in prov.dates else -10**6
            for t, d in enumerate(panel_obj.calendar):
                di = prov.dates.index(d)
                if di >= list_idx:
                    close[t, j] = prov.closes[sym][di]
    ret = np.full_like(close, np.nan)
    ret[20:] = np.where(close[:-20] > 0, close[20:] / close[:-20] - 1.0, np.nan)
    rev = -ret
    arr_ret = np.asarray(env["lineage"].get_content(res["artifact_ids"]["feature.ret_20"]))
    arr_rev = np.asarray(env["lineage"].get_content(res["artifact_ids"]["feature.reversal_20"]))
    arr_dup = np.asarray(env["lineage"].get_content(res["artifact_ids"]["feature.reversal_dup"]))
    assert arr_ret.shape == (n_days, n_syms)
    assert np.allclose(arr_ret.astype(np.float64), ret, equal_nan=True, atol=1e-5)
    assert np.allclose(arr_rev.astype(np.float64), rev, equal_nan=True, atol=1e-5)
    # common subexpression reuse: identical resolved AST -> same array values/artifact
    assert np.allclose(arr_dup, arr_rev, equal_nan=True)
    assert res["artifact_ids"]["feature.reversal_dup"] == res["artifact_ids"]["feature.reversal_20"]
    # content-addressed dedup: both features resolve to exactly one cached artifact
    assert env["lineage"].get_record(res["artifact_ids"]["feature.reversal_dup"])["content_hash"] == env["lineage"].get_record(res["artifact_ids"]["feature.reversal_20"])["content_hash"]
    # residual_reversal is rank-OLS residualization on the synthetic panel; verify finite and
    # independent of future rows: truncation test must pass for composed features
    tr = env["lineage"].get_content(res["artifact_ids"]["validation.truncation_test"])
    assert tr["passed"] is True
    assert "residual_reversal" in tr["features"] and tr["features"]["residual_reversal"]["passed"] is True
    arr_res = np.asarray(env["lineage"].get_content(res["artifact_ids"]["feature.residual_reversal"]))
    assert np.isfinite(arr_res).sum() > 0


# --------------------------------------------- effective-universe transforms
def _variant_spec(env: dict[str, Any], transform: dict[str, Any], *, experiments: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = mutation_spec(env["provider"])
    raw["spec"]["data"]["version"] = env["dv"]
    raw["spec"]["transformations"] = [transform]
    raw["spec"]["signals"] = {"primary": {"feature": transform["output"], "direction": "ascending"}}
    raw["spec"]["experiments"] = {
        "type": "baseline", "baseline": {}, "variations": [],
        "periods": [{"name": "full", "start": env["provider"].dates[300].isoformat(), "end": env["provider"].dates[-1].isoformat()}],
    }
    if experiments is not None:
        raw["spec"]["experiments"] = experiments
    return validate_spec_v2(raw)


def _variant_eligible(prov: MutationSyntheticProvider, row_idx: int, *, min_price: float, min_amt20: float, markets: tuple[str, ...], symbols: list[str] | None = None, min_listing_days: int = 250) -> np.ndarray:
    syms = symbols if symbols is not None else prov.symbols
    n = len(syms)
    out = np.zeros(n, dtype=bool)
    for j, s in enumerate(syms):
        if s not in prov.exchanges or prov.exchanges[s] not in markets:
            continue
        if prov.dates[row_idx] < prov.list_dates[s]:
            continue
        list_idx = prov.dates.index(prov.list_dates[s]) if prov.list_dates[s] in prov.dates else -min_listing_days
        if row_idx - list_idx < min_listing_days:
            continue
        close = prov.closes[s]
        if close[row_idx] < min_price:
            continue
        if row_idx < 19:
            continue
        amts = [close[t] * prov.volumes[s][t] for t in range(row_idx - 19, row_idx + 1)]
        if float(np.mean(amts)) < min_amt20:
            continue
        out[j] = True
    return out


def test_effective_universe_transform_recomputed_and_cached_separately(tmp_path: Path):
    env = _simple_env(tmp_path)
    transform = {"op": "rank", "input": "vol_20", "output": "vol_rank"}
    base = _variant_spec(env, transform)
    plan_b, res_b = _run(env, base)
    aid_b = res_b["artifact_ids"]["transform.vol_rank"]
    meta_b = env["lineage"].get_record(aid_b)["metadata"]
    assert meta_b["stats"]["reference_universe_mode"] == "effective"
    assert meta_b["stats"]["references_base_universe"] is True

    # variant changing market + price + liquidity filters inside the same plan
    exps = {
        "type": "paired_comparison", "baseline": {},
        "variations": [{
            "name": "small_univ",
            "overrides": {"universe": {"markets": ["SZ"], "min_price": 12.0, "min_avg_amount_20": 15_000_000.0}},
        }],
        "periods": [{"name": "full", "start": env["provider"].dates[300].isoformat(), "end": env["provider"].dates[-1].isoformat()}],
    }
    spec = _variant_spec(env, transform, experiments=exps)
    plan, res = _run(env, spec)
    rec_b = _exp_record(env, res, plan, "baseline")
    rec_v = _exp_record(env, res, plan, "small_univ")
    assert rec_b["transform_reference"]["effective_differs_from_base"] is False
    assert rec_v["transform_reference"]["effective_differs_from_base"] is True
    tr_info = rec_v["transform_reference"]["transform"]
    assert tr_info["reference_universe_mode"] == "effective"
    assert tr_info["references_base_universe"] is False
    assert tr_info["artifact_id"] != aid_b
    assert rec_b["transform_reference"]["transform"]["artifact_id"] == aid_b
    # independent verification at the first signal rows: rank computed only over the
    # effective variant universe (filtered values NaN elsewhere)
    from quantlab.engine import analytics as an
    from quantlab.experiments.low_liquidity_research import load_research_panel
    from quantlab.timeutil import parse_date

    prov = env["provider"]
    var_arr = np.asarray(env["lineage"].get_content(tr_info["artifact_id"]))
    base_arr = np.asarray(env["lineage"].get_content(aid_b))
    assert var_arr.shape == base_arr.shape
    assert not np.allclose(var_arr, base_arr, equal_nan=True)
    assert tr_info["universe_mean_eligible_names"] < meta_b["stats"]["universe_mean_eligible_names"]
    panel_obj = load_research_panel(
        env["store"], start_date=parse_date(base["spec"]["data"]["start"]),
        end_date=parse_date(base["spec"]["data"]["end"]), warmup_calendar_days=int(base["spec"]["data"]["warmup_days"]),
        label_buffer_days=45, float_shares_overlay=None,
    )
    feat_arr = np.asarray(env["lineage"].get_content(res["artifact_ids"]["feature.vol_20"]))
    schedule = an.signal_schedule(panel_obj, parse_date(base["spec"]["data"]["start"]), parse_date(base["spec"]["data"]["end"]), frequency="weekly", every_n=5)
    checked = 0
    for gi, srow in enumerate(schedule):
        if gi >= var_arr.shape[0]:
            break
        d = panel_obj.calendar[srow["signal_row"]]
        row_idx = prov.dates.index(d)
        elig = _variant_eligible(prov, row_idx, min_price=12.0, min_amt20=15_000_000.0, markets=("SZ",), symbols=list(panel_obj.symbols))
        finite = np.isfinite(var_arr[gi])
        base_finite = np.isfinite(base_arr[gi]) if gi < base_arr.shape[0] else np.zeros(len(panel_obj.symbols), dtype=bool)
        assert not np.any(finite & ~elig), f"variant transform has values outside effective universe at {d}"
        if np.any(elig & base_finite):
            assert np.any(finite & elig)
            vals = np.where(elig & np.isfinite(feat_arr[srow["signal_row"]]), feat_arr[srow["signal_row"]], np.nan)
            exp = _rank01(vals.astype(np.float64))
            assert np.allclose(var_arr[gi].astype(np.float64)[elig], exp[elig], equal_nan=True, atol=1e-5)
        checked += 1
        if checked >= 3:
            break
    assert checked > 0
    # cache key/lineage: distinct transform artifact metadata signature recorded
    meta_v = env["lineage"].get_record(tr_info["artifact_id"])["metadata"]
    assert meta_v["reference_universe_signature"] != meta_b["reference_universe_signature"]
    assert meta_v["runtime_cache_key"] != meta_b["runtime_cache_key"]

    # explicit fixed reference universe: same transform uses base universe for ranking
    transform_base = {"op": "rank", "input": "vol_20", "output": "vol_rank", "reference_universe": "base"}
    spec_base_ref = _variant_spec(env, transform_base, experiments=exps)
    plan2, res2 = _run(env, spec_base_ref)
    rec_v2 = _exp_record(env, res2, plan2, "small_univ")
    tr2 = rec_v2["transform_reference"]["transform"]
    assert tr2["reference_universe_mode"] == "base"
    assert tr2["artifact_id"] == res2["artifact_ids"]["transform.vol_rank"]
    assert tr2.get("reused_base_array") is True
    # explicit fixed universe
    transform_fixed = {
        "op": "rank", "input": "vol_20", "output": "vol_rank", "reference_universe": "fixed",
        "fixed_universe": {"markets": ["SZ"], "min_price": 12.0, "min_avg_amount_20": 15_000_000.0},
    }
    spec_fixed = _variant_spec(env, transform_fixed, experiments=exps)
    plan3, res3 = _run(env, spec_fixed)
    rec_b3 = _exp_record(env, res3, plan3, "baseline")
    rec_v3 = _exp_record(env, res3, plan3, "small_univ")
    tr3_b = rec_b3["transform_reference"]["transform"]
    tr3_v = rec_v3["transform_reference"]["transform"]
    assert tr3_b["reference_universe_mode"] == "fixed"
    # baseline and variant experiments share the same explicit fixed reference universe
    assert tr3_b["artifact_id"] == tr3_v["artifact_id"]
    assert tr3_b["reference_universe_signature"] == tr3_v["reference_universe_signature"]


def test_all_cross_section_transforms_respect_effective_universe(tmp_path: Path):
    env = _simple_env(tmp_path)
    raw = mutation_spec(env["provider"])
    raw["spec"]["data"]["version"] = env["dv"]
    spec = validate_spec_v2(raw)
    plan = compile_spec_v2(spec, store=env["store"], lineage=env["lineage"])
    ex = ResearchExecutor(env["store"], plan, lineage=env["lineage"])
    ex.ensure_panel()
    ex.ensure_data_node()
    ex.ensure_features()
    ex._ensure_grid()
    grid_rows = ex._grid_rows
    assert grid_rows is not None
    x = ex._feature_arrays["vol_20"][grid_rows].astype(np.float64)
    variant_univ = dict(spec["spec"]["universe"])
    variant_univ.update({"markets": ["SZ"], "min_price": 12.0})
    mask = ex._universe_mask(variant_univ)[grid_rows]
    for op, t in (
        ("rank", {"op": "rank", "input": "vol_20", "output": "o"}),
        ("percentile", {"op": "percentile", "input": "vol_20", "output": "o"}),
        ("zscore", {"op": "zscore", "input": "vol_20", "output": "o", "min_names": 2}),
        ("winsorize", {"op": "winsorize", "input": "vol_20", "output": "o", "lower": 0.05, "upper": 0.95}),
        ("quantile_group", {"op": "quantile_group", "input": "vol_20", "output": "o", "groups": 5}),
        ("neutralize", {"op": "neutralize", "input": "vol_20", "output": "o", "controls": ["industry"], "include_industry": True, "min_names": 10}),
        ("residualize", {"op": "residualize", "input": "vol_20", "output": "o", "controls": ["market_cap"], "min_names": 10}),
        ("industry_neutralize", {"op": "industry_neutralize", "input": "vol_20", "output": "o", "min_names": 10}),
        ("market_cap_neutralize", {"op": "market_cap_neutralize", "input": "vol_20", "output": "o", "min_names": 10}),
    ):
        out, stats = ex._apply_transform(t, x, grid_rows, universe=variant_univ)
        finite = np.isfinite(out)
        # masked-out universe members must never receive a value
        assert not np.any(finite & ~mask), op
        assert stats["universe_signature"] == ex._universe_signature(variant_univ)
        assert not stats.get("references_base_universe", False)
        # base mask yields a different cross-section output where the universes differ
        out_base, _ = ex._apply_transform(t, x, grid_rows, universe=spec["spec"]["universe"])
        assert np.isfinite(out_base).sum() >= np.isfinite(out).sum()
        if op in ("rank", "percentile", "zscore", "winsorize", "quantile_group"):
            assert finite.any()
            assert np.isfinite(out).sum() < np.isfinite(out_base).sum()


# ---------------------------------------- quality gate evidence + fault injection
def test_quality_gate_real_statuses_and_fault_injection(env: dict[str, Any]):
    # 1) delisting: data-quality FAIL is preserved even when settlement policy is PASS
    ex = ResearchExecutor(env["store"], compile_spec_v2(env["spec"], store=env["store"], lineage=env["lineage"]), lineage=env["lineage"])
    d_fail = ex._qg_delisting({"delisting": {"level": "FAIL", "metrics": {"delisted_alignment_within_30d_fraction": 0.1}}})
    assert d_fail["status"] == "FAIL"
    assert d_fail["evidence"]["data_quality_status"] == "FAIL"
    assert d_fail["evidence"]["settlement_policy_status"] == "PASS"
    assert d_fail["evidence"]["component_statuses"] == {"data_quality": "FAIL", "settlement_policy": "PASS"}
    d_missing = ex._qg_delisting({})
    assert d_missing["status"] == "INCONCLUSIVE"
    d_ok = ex._qg_delisting({"delisting": {"level": "PASS", "metrics": {}}})
    assert d_ok["status"] == "PASS"

    # 2) tradability derived from actual run evidence
    assert ex._qg_tradability(None, {})["status"] == "INCONCLUSIVE"
    t_cash = ex._qg_tradability({
        "status": "ok", "avg_cash_weight": 0.9, "avg_positions": 1.0, "fill_rate_proxy": 0.9,
        "rejected_order_count": 0, "info": {}, "metrics": {"trade_count": 10},
    }, {"execution": {"level": "PASS", "metrics": {"limit_status_date_coverage": 0.8}}})
    assert t_cash["status"] == "FAIL"
    assert t_cash["evidence"]["component_statuses"]["capital_utilization"] == "FAIL"
    t_fills = ex._qg_tradability({
        "status": "ok", "avg_cash_weight": 0.05, "avg_positions": 20.0, "fill_rate_proxy": 0.2,
        "rejected_order_count": 40, "info": {"rejection_reasons": {"limit_up": 40}}, "metrics": {"trade_count": 10},
    }, {"execution": {"level": "PASS", "metrics": {"limit_status_date_coverage": 0.8}}})
    assert t_fills["status"] == "FAIL"
    assert t_fills["evidence"]["component_statuses"]["fill_rate"] == "FAIL"
    assert t_fills["evidence"]["unfilled_reasons"] == {"limit_up": 40}
    t_missing = ex._qg_tradability({
        "status": "ok", "avg_cash_weight": 0.05, "avg_positions": 20.0, "fill_rate_proxy": None,
        "rejected_order_count": None, "info": {}, "metrics": {"trade_count": 10},
    }, {})
    assert t_missing["status"] == "INCONCLUSIVE"
    assert t_missing["evidence"]["component_statuses"]["fill_rate"] == "INCONCLUSIVE"
    # healthy run with open_full fill model => WARNING only due to unconstrained liquidity assumption
    t_ok = ex._qg_tradability({
        "status": "ok", "avg_cash_weight": 0.03, "avg_positions": 25.0, "fill_rate_proxy": 0.95,
        "rejected_order_count": 2, "info": {"rejection_reasons": {"limit_up": 2}}, "metrics": {"trade_count": 40},
    }, {"execution": {"level": "PASS", "metrics": {"limit_status_date_coverage": 0.8}}})
    assert t_ok["status"] == "WARNING"
    assert t_ok["evidence"]["component_statuses"]["capital_utilization"] == "PASS"
    assert t_ok["evidence"]["component_statuses"]["fill_rate"] == "PASS"

    # 3) reproducibility: hashes alone are traceability only -> INCONCLUSIVE
    r0 = ex._qg_reproducibility({"status": "ok"})
    assert r0["status"] == "WARNING"  # traceable but artifacts incomplete, no independent recompute
    assert r0["evidence"]["levels"]["traceable"] is True
    assert r0["evidence"]["levels"]["independent_recompute"] is False
    ex.results["validation"]["reproducibility"] = {"independent_recompute": True, "fully_identical": True, "reproduction_class": "IDENTICAL"}
    r1 = ex._qg_reproducibility({"status": "ok"})
    assert r1["status"] == "PASS"
    assert r1["evidence"]["levels"]["fully_identical"] is True
    ex.results["validation"]["reproducibility"] = {"independent_recompute": True, "numerically_equal": False, "class": "DIFFERENT"}
    r2 = ex._qg_reproducibility({"status": "ok"})
    assert r2["status"] == "FAIL"
    ex.results["validation"]["reproducibility"] = {"independent_recompute": True, "numerically_equal": True, "class": "NUMERICALLY_EQUIVALENT"}
    r3 = ex._qg_reproducibility({"status": "ok"})
    assert r3["status"] == "PASS"
    assert r3["evidence"]["reproduction_class"] == "NUMERICALLY_EQUIVALENT"

    # 4) engine end-to-end: quality gate consumes derived evidence (no hardcoded PASS)
    plan, res = _run(env, env["spec"])
    gate = env["lineage"].get_content(res["artifact_ids"]["validation.quality_gate"])
    by_id = {c["check_id"]: c for c in gate["checks"]}
    assert by_id["delisting"]["evidence"]["component_statuses"]["data_quality"] in ("PASS", "WARNING", "FAIL", "INCONCLUSIVE")
    assert by_id["delisting"]["status"] == ex._worst_status([
        by_id["delisting"]["evidence"]["data_quality_status"],
        by_id["delisting"]["evidence"]["settlement_policy_status"],
    ])
    assert by_id["tradability"]["evidence"]["component_statuses"]
    assert by_id["tradability"]["status"] == ex._worst_status(list(by_id["tradability"]["evidence"]["component_statuses"].values()))
    assert by_id["reproducibility"]["status"] == "INCONCLUSIVE"
    assert by_id["reproducibility"]["evidence"]["levels"]["traceable"] is True
    # holdout check is no longer PASS for EXPLORATORY viewed history
    assert by_id["holdout_used_check"]["status"] == "WARNING"
    assert gate["formal_alpha_allowed"] is False
    # overall cannot be PASS because reproducibility is critical INCONCLUSIVE
    assert gate["overall_status"] in ("INCONCLUSIVE", "WARNING", "FAIL")
    # benchmark validity no longer WARNING due to status-key mismatch when cv passes
    assert by_id["benchmark_validity"]["status"] == "PASS", by_id["benchmark_validity"]
    assert by_id["benchmark_validity"]["evidence"]["cross_validation_status_by_period"]

    # 5) QG propagation: FAIL/WARNING/INCONCLUSIVE states reach the upper gate
    store = env["store"]
    base_ctx = {
        "look_ahead": {"passed": True},
        "survivorship": {"status": "PASS"},
        "selection": {"status": "PASS"},
        "overfitting": {"status": "PASS"},
        "train_test_leakage": {"status": "PASS"},
        "label_leakage": {"status": "PASS"},
        "pit_availability": {"status": "PASS"},
        "benchmark_audit": {"status": "PASS"},
        "transaction_cost": {"status": "PASS"},
        "liquidity": {"status": "PASS"},
        "capacity": {"status": "PASS"},
        "delisting": {"status": "PASS"},
        "corporate_actions": {"status": "PASS"},
        "missing_data": {"status": "PASS"},
        "multiple_testing": {"status": "PASS"},
        "reproducibility": {"status": "PASS"},
        "target_vs_actual": {"status": "PASS"},
        "holdout_used": {"status": "PASS"},
        "holdout_used_check": {"status": "PASS"},
        "data_snooping": {"status": "PASS"},
        "data_version_consistency": {"run_data_version": env["dv"], "spec_data_version": env["dv"]},
    }
    spec_ok = {"research_id": "synthetic_qg", "data_version": env["dv"], "research_stage": "EXPLORATORY"}
    ok_res = qg.run_quality_gate(store, spec_ok, base_ctx)
    assert ok_res["overall_status"] == "PASS"
    # critical FAIL -> overall FAIL, formal & exploratory blocked
    crit = {**base_ctx, "look_ahead": {"passed": False}}
    crit_res = qg.run_quality_gate(store, spec_ok, crit)
    assert crit_res["overall_status"] == "FAIL"
    assert crit_res["formal_alpha_allowed"] is False
    assert crit_res["exploratory_allowed"] is False
    assert "look_ahead" in crit_res["critical_failures"]
    # non-critical FAIL (e.g. delisting data-quality) is never PASS; preserved as failed check
    noncrit = {**base_ctx, "delisting": {"status": "FAIL", "evidence": {"data_quality_status": "FAIL"}}}
    nc_res = qg.run_quality_gate(store, spec_ok, noncrit)
    assert nc_res["overall_status"] != "PASS"
    assert "delisting" in nc_res["failed_checks"]
    assert nc_res["formal_alpha_allowed"] is False
    # missing evidence -> INCONCLUSIVE, never PASS
    inc = {**base_ctx}
    inc.pop("reproducibility")
    inc_res = qg.run_quality_gate(store, spec_ok, inc)
    assert inc_res["overall_status"] == "INCONCLUSIVE"
    assert "reproducibility" in inc_res["inconclusive_checks"]
    # WARNING propagates
    warn = {**base_ctx, "data_snooping": {"status": "WARNING"}}
    warn_res = qg.run_quality_gate(store, spec_ok, warn)
    assert warn_res["overall_status"] == "WARNING"
    assert "data_snooping" in warn_res["warning_checks"]


# ------------------------------- multi-period CV + matched-random seed reporting
def test_multiperiod_benchmark_cv_and_matched_random_seed_names(tmp_path: Path):
    env = _simple_env(tmp_path)
    prov = env["provider"]
    raw = mutation_spec(prov)
    raw["spec"]["data"]["version"] = env["dv"]
    raw["spec"]["experiments"] = {
        "type": "baseline", "baseline": {}, "variations": [],
        "periods": [
            {"name": "full", "start": prov.dates[300].isoformat(), "end": prov.dates[-1].isoformat()},
            {"name": "aligned", "start": prov.dates[400].isoformat(), "end": prov.dates[-1].isoformat()},
        ],
    }
    raw["spec"]["benchmarks"] = ["theoretical_equal_weight", "csi500"]
    spec = validate_spec_v2(raw)
    plan, res = _run(env, spec)
    # multi-period benchmark cross-validation persisted (both periods present and evaluated)
    gate = env["lineage"].get_content(res["artifact_ids"]["validation.quality_gate"])
    by_id = {c["check_id"]: c for c in gate["checks"]}
    cv = by_id["benchmark_validity"]["evidence"]["cross_validation_status_by_period"]
    assert set(cv) == {"full", "aligned"}
    assert by_id["benchmark_validity"]["status"] == "PASS"
    rep = env["lineage"].get_content(res["artifact_ids"]["report"])
    for pname in ("full", "aligned"):
        row = rep["benchmark_validity"]["theoretical_equal_weight"][pname]
        assert row is not None
        assert row.get("cross_validation_vs_engine_ew", {}).get("status") == "PASS"

    # matched-random seeds must not collide by report name
    from quantlab.engine import matched_random as mr  # noqa: F401
    from quantlab.engine.report import build_payload

    # construct minimal synthetic results object containing two seeded matched-random nodes
    def node_content(mode: str, seed: int) -> dict[str, Any]:
        return {
            "name": mode, "report_name": f"{mode}_seed{seed}" if mode == "randomized_matched_sampling" else mode,
            "mode": mode, "seed": seed if mode == "randomized_matched_sampling" else None, "seed_recorded": seed,
            "sampling": "random_eligible" if mode == "randomized_matched_sampling" else None,
            "periods": {"full": {"diagnostics": {"aggregate": {"n": 1}}, "metrics": {"cumulative_return": 0.01}, "overlap_vs_deterministic_nearest": 0.5}},
        }
    results = {
        "experiments": {"by_id": {}}, "analytics": {}, "benchmarks": {"indices": {}},
        "validation": {}, "quality_gate": {}, "acceptance": {},
        "matched_random": {
            "benchmark.deterministic_nearest_match": node_content("deterministic_nearest_match", 0),
            "benchmark.randomized_matched_sampling.0": node_content("randomized_matched_sampling", 0),
            "benchmark.randomized_matched_sampling.1": node_content("randomized_matched_sampling", 1),
        },
    }
    payload = build_payload(spec, plan, results)
    mr_summary = payload["benchmark_validity"]["matched_random"]
    assert set(mr_summary) == {
        "deterministic_nearest_match",
        "randomized_matched_sampling_seed0",
        "randomized_matched_sampling_seed1",
    }
    assert mr_summary["randomized_matched_sampling_seed0"]["seed"] == 0
    assert mr_summary["randomized_matched_sampling_seed1"]["seed"] == 1


def test_monthly_rebalance_benchmark_cache_key_and_cross_validation(tmp_path: Path):
    """Independent theoretical EW depends on rebalance frequency; cache key must include it."""
    from quantlab.engine.expander import apply_overrides
    from quantlab.engine.spec_v2 import validate_spec_v2

    env = _simple_env(tmp_path)
    base = validate_spec_v2(mutation_spec(env["provider"]) | {"spec": {**mutation_spec(env["provider"])["spec"], "data": {**mutation_spec(env["provider"])["spec"]["data"], "version": env["dv"]}}})
    monthly = apply_overrides(base, {"portfolio": {"rebalance": "monthly", "top_n": 20}})
    weekly = apply_overrides(base, {"portfolio": {"rebalance": "weekly", "top_n": 20}})
    for name, spec in (("monthly", monthly), ("weekly", weekly)):
        plan, res = _run(env, spec)
        bnode = next(n for n in plan["nodes"] if n["node_id"].startswith("benchmark.theoretical_equal_weight"))
        gate = env["lineage"].get_content(res["artifact_ids"]["validation.quality_gate"])
        bv = next(c for c in gate["checks"] if c["check_id"] == "benchmark_validity")
        assert bv["evidence"]["cross_validation_status_by_period"]["full"] == "PASS", bv
        theo = env["lineage"].get_content(res["artifact_ids"][bnode["node_id"]])
        assert theo["periods"]["full"]["metrics"].get("n_rebalances") is not None
        if name == "monthly":
            monthly_key = bnode["cache_key"]
            monthly_aid = res["artifact_ids"][bnode["node_id"]]
        else:
            weekly_key = bnode["cache_key"]
            weekly_aid = res["artifact_ids"][bnode["node_id"]]
    assert monthly_key != weekly_key
    assert monthly_aid != weekly_aid


def test_tradability_reads_engine_execution_capacity_fill_and_rejections(env: dict[str, Any]):
    """F1: rejected orders/reasons live under info.execution_capacity; fill rate must be derived."""
    plan = compile_spec_v2(env["spec"], store=env["store"], lineage=env["lineage"])
    ex = ResearchExecutor(env["store"], plan, lineage=env["lineage"])
    rec = {
        "status": "ok", "avg_cash_weight": 0.03, "avg_positions": 25.0,
        "fill_rate_proxy": None, "rejected_order_count": None, "metrics": {"trade_count": 100},
        "info": {"execution_capacity": {"order_count": 105, "rejected_order_count": 5, "rejected_by_reason": {"missing_bar": 3, "limit_up": 2}}},
    }
    res = ex._qg_tradability(rec, {"execution": {"level": "PASS", "metrics": {"limit_status_date_coverage": 0.8}}})
    comps = res["evidence"]["component_statuses"]
    assert comps["fill_rate"] == "PASS"
    assert res["evidence"]["fills"]["rejected_order_count"] == 5
    assert res["evidence"]["unfilled_reasons"] == {"missing_bar": 3, "limit_up": 2}
    assert abs(res["evidence"]["fills"]["fill_rate_proxy"] - 100 / 105) < 1e-12
    assert res["status"] == "WARNING"  # open_full liquidity assumption; no longer INCONCLUSIVE from missing fills
