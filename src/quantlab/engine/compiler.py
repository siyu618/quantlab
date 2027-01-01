"""Research Spec V2 compiler: spec → validated typed DAG → execution plan.

Stages: Parse → Schema Validation → Semantic Validation → Capability
Resolution → Data Dependency Resolution → Experiment Expansion → DAG
Construction → Execution Plan (execution separate in ``engine.executor``).

Every node records node id, operator id + version, inputs/outputs, deps,
effective params, cache key, estimated resources, data dependencies and quality
requirements.  The plan carries a parameter binding trace (config field →
consuming operator → node) and a stable deterministic ``plan_hash``.  Unknown
operators / unsupported capabilities raise ``UNSUPPORTED_CAPABILITY``.
"""

from __future__ import annotations

import json
import math
from typing import Any

from quantlab.engine import expressions as ex
from quantlab.engine import external_factors as extf
from quantlab.engine import operators as ops
from quantlab.engine import spec_v2 as sv2
from quantlab.engine.expander import plan_experiments
from quantlab.engine.expressions import expression_hash
from quantlab.engine.lineage import (
    TRADING_RULE_VERSION,
    LineageStore,
    cache_key,
    component_code_fingerprint,
)
from quantlab.errors import QuantlabError

PLAN_VERSION = "phase4_1_plan_v1"

KNOWN_DATASETS = {
    "stock_bars", "adj_factors", "stock_dividends", "stock_list", "delistings",
    "trade_calendar", "st_status", "limit_status", "share_capital",
    "float_shares_daily", "trading_status_history", "industry_csrc", "index_bars",
    "index_constituents", "name_changes", "industry_sw", "suspensions",
}


class CompileError(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_COMPILE_ERROR", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.detail = detail


def _is_normalized(spec: Any) -> bool:
    return isinstance(spec, dict) and isinstance(spec.get("spec"), dict) and isinstance(spec["spec"].get("features"), dict) and all(isinstance(v, dict) and "ast" in v for v in spec["spec"]["features"].values())


def _ast_datasets(ast: dict[str, Any]) -> set[str]:
    deps = ex.expression_deps(ast)
    out: set[str] = set()
    for f in deps.get("fields", []):
        fs = ex.FIELDS.get(f)
        if fs:
            out.update(fs.deps)
    for fid in deps.get("existing_factors", []):
        out.update({"stock_bars", "adj_factors", "stock_dividends", "trade_calendar"})
        low = fid.lower()
        if any(k in low for k in ("cap", "share", "float", "restricted")):
            out.update({"share_capital", "float_shares_daily"})
        if "industry" in low:
            out.add("industry_csrc")
    return out


def _check_operator_available(name: str, *, context: str) -> dict[str, Any]:
    try:
        desc = ops.describe_operator(name)
    except KeyError as exc:
        raise CompileError(f"{context}: operator {name!r} is not registered", code="UNSUPPORTED_CAPABILITY") from exc
    if not desc.get("available", False):
        raise CompileError(
            f"{context}: operator {name!r} is unavailable: {desc.get('unavailable_reason') or 'no implementation'}",
            code="UNSUPPORTED_CAPABILITY", detail={"operator": name, "reason": desc.get("unavailable_reason")},
        )
    return desc


def _datasets_available(store: Any, required: set[str]) -> dict[str, Any]:
    status: dict[str, Any] = {}
    if store is None:
        return {"checked": False, "required": sorted(required)}
    for ds in sorted(required):
        present = False
        n_files = 0
        try:
            files = store.dataset_files(ds)
            n_files = len(files)
            present = n_files > 0
        except Exception:  # noqa: BLE001
            present = False
        status[ds] = {"present": present, "n_files": n_files}
    return {"checked": True, "required": sorted(required), "datasets": status}


def _resolve_portfolio_operator(spec: dict[str, Any]) -> list[str]:
    sp = spec["spec"]
    pf = sp["portfolio"]
    method_map = {
        "top_n": "top_n", "bottom_n": "bottom_n", "quantile_select": "quantile_select",
        "equal_weight": "equal_weight",
    }
    op_name = method_map[pf["method"]]
    needed = [op_name]
    if pf["weighting"] == "equal_weight":
        needed.append("equal_weight")
    else:
        needed.append(pf["weighting"])
    if pf.get("buffer_exit_rank") or pf.get("min_hold_days") or pf.get("max_turnover_per_rebalance"):
        needed.append("turnover_constraint")
    needed.extend(["position_limit", "rebalance", "next_open_execution", "transaction_cost", "liquidity_constraint", "slippage", "delisting_settlement"])
    if sp["execution"].get("impact_model", "none") != "none":
        needed.append("market_impact")
    return needed


def experiment_cache_key(eff_spec: dict[str, Any], period: dict[str, Any], signal_cache_key: str, data_cache_key: str, *, seed: int | None = None) -> str:
    sp = eff_spec["spec"]
    signals_eff = {}
    for name, s in sp["signals"].items():
        if name == "primary" or not s.get("alias_of"):
            feat = s["feature"]
            feat_meta = None
            if feat in sp["features"]:
                feat_meta = sp["features"][feat]["expression"]
            else:
                for t in sp["transformations"]:
                    if t["output"] == feat:
                        feat_meta = t["op"]
                        break
            signals_eff[name] = {"feature": feat, "feature_def": feat_meta, "direction": s["direction"]}
    params = {
        "period": period,
        "universe": sp["universe"],
        "portfolio": sp["portfolio"],
        "execution": sp["execution"],
        "costs": sp["costs"],
        "signals": signals_eff,
        "transformations": sp["transformations"],
        "features": {
            name: (meta.get("expression_hash") or meta.get("expression"))
            for name, meta in sorted(sp["features"].items())
        },
        "random_seed": sp["resources"]["random_seed"] if seed is None else seed,
    }
    import hashlib

    cfg_hash = hashlib.sha256(json.dumps(params, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return cache_key(
        node_type="experiment",
        operator_id="backtest_single_factor",
        operator_version="1",
        effective_params=params,
        input_artifact_ids=[data_cache_key, signal_cache_key],
        data_version=sp["data"]["version"],
        config_hash=cfg_hash,
        code_fingerprint=component_code_fingerprint("engine"),
        seed=int(params["random_seed"]),
        adjustment_version=str(sp["data"].get("adjustment", "total_return")) + "_v1",
        trading_rule_version=TRADING_RULE_VERSION,
    )


def validate_semantics(spec: dict[str, Any], *, store: Any = None, allow_data_mismatch: bool = False) -> dict[str, Any]:
    """Semantic validation and capability/data-dependency resolution."""
    sp = spec["spec"]
    errors: list[str] = []
    warnings: list[str] = []
    data = sp["data"]
    # data version / range checks
    if store is not None:
        try:
            dv_store = store.compute_data_version(record=False)
            if dv_store and data["version"] != dv_store:
                if allow_data_mismatch:
                    warnings.append(f"spec data.version {data['version']} != warehouse {dv_store} (allowed)")
                else:
                    raise CompileError(
                        f"data version mismatch: spec={data['version']} warehouse={dv_store}",
                        code="E_DATA_VERSION_MISMATCH", detail={"spec": data["version"], "warehouse": dv_store},
                    )
        except CompileError:
            raise
        except Exception:  # noqa: BLE001
            pass
    # warm-up: max trailing lookback in trading days
    max_lookback = 1
    for meta in sp["features"].values():
        max_lookback = max(max_lookback, int(meta["deps"].get("max_daily_lookback", 0)))
    required_span = int(math.ceil(1.6 * max_lookback) + 20) if max_lookback > 1 else 0
    if int(data["warmup_days"]) < required_span:
        errors.append(
            f"spec.data.warmup_days={data['warmup_days']} insufficient for max daily lookback {max_lookback} "
            f"(requires >= {required_span} calendar days; set data.warmup_days explicitly)"
        )
    # periods / train/validation/test range sanity
    for p in sp["experiments"].get("periods", []):
        if p["start"] < data["start"] or p["end"] > data["end"]:
            errors.append(f"experiment period {p['name']} outside data window")
    for key in ("train_period", "test_period"):
        v = sp["validation"].get(key)
        if isinstance(v, dict):
            s, e = v.get("start"), v.get("end")
            if s and e and s >= e:
                errors.append(f"validation.{key} start must be < end")
    if sp["validation"].get("walk_forward", {}).get("enabled") and sp["experiments"].get("type") != "walk_forward":
        errors.append("validation.walk_forward.enabled=true requires experiments.type=walk_forward (splits are only materialized by walk_forward experiments)")
    # external frozen factor provenance preflight (when a store is available)
    if store is not None:
        for _fname, meta in sp["features"].items():
            ext = extf.external_meta_from_spec_feature(meta)
            if ext is None:
                continue
            try:
                extf.verify_external_artifacts(ext, data_version=data["version"], start=data["start"], end=data["end"])
            except extf.ExternalFactorError as exc:
                raise CompileError(str(exc), code=exc.code, detail=exc.detail) from exc
    # expression functions availability
    referenced_operators: list[str] = []
    for fname, meta in sp["features"].items():
        for fn in meta["deps"]["functions"]:
            _check_operator_available(fn, context=f"feature {fname}")
            referenced_operators.append(fn)
        if meta["deps"].get("existing_factors"):
            _check_operator_available("existing_factor", context=f"feature {fname}")
            referenced_operators.append("existing_factor")
    for t in sp["transformations"]:
        _check_operator_available(t["op"], context=f"transformation {t['output']}")
        referenced_operators.append(t["op"])
    for opname in _resolve_portfolio_operator(spec):
        _check_operator_available(opname, context="portfolio/execution")
        referenced_operators.append(opname)
    for b in sp["benchmarks"]:
        if b["name"] in ("theoretical_equal_weight", "tradable_equal_weight", "csi300", "csi500", "csi1000", "csi2000", "random_top_n", "deterministic_nearest_match", "randomized_matched_sampling", "cash"):
            referenced_operators.append("load_benchmark" if b["name"] not in ("deterministic_nearest_match", "randomized_matched_sampling") else "matched_random")
        else:
            raise CompileError(f"unsupported benchmark {b['name']!r}", code="UNSUPPORTED_CAPABILITY")
    for sname in sp["statistics"]:
        _check_operator_available(sname, context="statistics")
        referenced_operators.append(sname)
    for required_op in ("rebalance", "next_open_execution", "transaction_cost", "liquidity_constraint", "slippage", "delisting_settlement", "quality_gate"):
        _check_operator_available(required_op, context="execution/validation")
    if sp["validation"].get("truncation_test"):
        _check_operator_available("truncation_test", context="validation")
    if sp["attribution"].get("enabled"):
        _check_operator_available("attribution", context="attribution")
    # quality gate check ids
    try:
        from quantlab.agent.quality_gate import CHECKS

        valid_checks = {cid for cid, _, _ in CHECKS}
        for g in sp["quality_gates"]:
            if g != "all" and g not in valid_checks:
                errors.append(f"unknown quality gate check {g!r}; available: {sorted(valid_checks)}")
    except Exception:  # noqa: BLE001
        pass
    # dataset deps
    required_ds: set[str] = {
        "stock_bars", "trade_calendar", "stock_list", "delistings", "st_status",
        "adj_factors", "stock_dividends",
    }
    for meta in sp["features"].values():
        required_ds |= _ast_datasets(meta.get("expanded_ast") or meta["ast"])
    for t in sp["transformations"]:
        if t.get("include_industry"):
            required_ds.add("industry_csrc")
        for c in t.get("controls", []):
            if c in ex.FIELDS:
                required_ds.update(ex.FIELDS[c].deps)
            elif c in sp["features"]:
                required_ds |= _ast_datasets(sp["features"][c]["ast"])
    if sp["universe"]["min_avg_amount_20"] > 0 or sp["universe"]["min_price"] > 0:
        required_ds.add("stock_bars")
    if sp["universe"]["min_market_cap"] > 0 or sp["universe"]["max_market_cap"] > 0:
        required_ds.update({"share_capital", "float_shares_daily"})
    for b in sp["benchmarks"]:
        if b["name"] in sv2.BENCHMARK_INDEX_SYMBOLS:
            required_ds.add("index_bars")
        if b["name"] in ("deterministic_nearest_match", "randomized_matched_sampling"):
            required_ds.add("industry_csrc")
    if sp["attribution"].get("enabled"):
        required_ds.add("industry_csrc")
    for ds in required_ds:
        if ds not in KNOWN_DATASETS:
            errors.append(f"unknown dataset dependency {ds!r}")
    ds_status = _datasets_available(store, required_ds)
    if ds_status.get("checked"):
        for ds, st in ds_status.get("datasets", {}).items():
            if not st["present"]:
                raise CompileError(f"required dataset {ds!r} is unavailable in the warehouse", code="E_DATA_UNAVAILABLE", detail={"dataset": ds})
    if errors:
        raise sv2.ResearchSpecV2Error("; ".join(errors), errors=errors)
    return {
        "ok": True,
        "warnings": warnings,
        "max_daily_lookback": max_lookback,
        "required_warmup_calendar_days": required_span,
        "required_datasets": sorted(required_ds),
        "dataset_status": ds_status,
        "referenced_operators": sorted(set(referenced_operators)),
    }


def compile_spec_v2(
    raw_spec: dict[str, Any],
    *,
    store: Any = None,
    lineage: LineageStore | None = None,
    allow_data_mismatch: bool = False,
) -> dict[str, Any]:
    """Compile a raw or normalized Research Spec V2 into an execution plan."""
    spec = raw_spec if _is_normalized(raw_spec) else sv2.validate_spec_v2(raw_spec)
    sp = spec["spec"]
    data = sp["data"]
    semantic = validate_semantics(spec, store=store, allow_data_mismatch=allow_data_mismatch)
    data_version = data["version"]
    adjustment_version = str(data.get("adjustment", "total_return")) + "_v1"
    component_fp = {c: component_code_fingerprint(c) for c in ("expression", "engine", "analytics", "report", "validation")}
    expansion = plan_experiments(spec, cached_experiment_ids=None)
    schedule_signature = _schedule_signature(sp, expansion)
    period_signature = [{"name": p["name"], "start": p["start"], "end": p["end"]} for p in expansion.get("periods", [])]
    universe_signature = sp["universe"]
    _check_unused_references(spec, expansion)

    nodes: dict[str, dict[str, Any]] = {}

    def add_node(
        node_id: str,
        operator_id: str,
        category: str,
        *,
        inputs: dict[str, str],
        outputs: dict[str, str],
        deps: list[str],
        effective_params: dict[str, Any],
        key: str,
        data_deps: list[str],
        quality_requirements: list[str] | None = None,
        estimated_resources: dict[str, Any] | None = None,
        description: str = "",
    ) -> dict[str, Any]:
        try:
            odesc = ops.describe_operator(operator_id)
            op_version = odesc["version"]
        except KeyError:
            odesc = {}
            op_version = "1"
        node = {
            "node_id": node_id,
            "operator_id": operator_id,
            "operator_version": op_version,
            "category": category,
            "description": description or (odesc.get("description") or ""),
            "inputs": inputs,
            "outputs": outputs,
            "deps": deps,
            "effective_params": effective_params,
            "cache_key": key,
            "estimated_resources": estimated_resources or {"relative": "medium"},
            "data_deps": sorted(set(data_deps)),
            "quality_requirements": quality_requirements or [],
        }
        nodes[node_id] = node
        return node

    # ----- data node
    data_node_id = "data.load_market_data"
    data_key = cache_key(
        node_type="data", operator_id="load_market_data", operator_version="1",
        effective_params={k: data[k] for k in ("dataset", "version", "start", "end", "warmup_days", "markets", "float_shares_overlay")},
        input_artifact_ids=[], data_version=data_version, code_fingerprint=component_fp["engine"],
        adjustment_version=adjustment_version,
    )
    add_node(
        data_node_id, "load_market_data", "data",
        inputs={}, outputs={"panel": "LLResearchPanel"},
        deps=[], effective_params={k: data[k] for k in ("dataset", "version", "start", "end", "warmup_days", "markets", "float_shares_overlay")},
        key=data_key, data_deps=semantic["required_datasets"],
        estimated_resources={"relative": "high", "memory_mb": 1500},
        description="Load daily PIT panel once (bars/calendar/universe/ST/industry/share references)",
    )

    # ----- feature nodes
    feature_keys: dict[str, str] = {}
    feature_datasets: dict[str, set[str]] = {}
    for fname, meta in sp["features"].items():
        ext_ref = extf.external_meta_from_spec_feature(meta)
        if ext_ref is not None:
            ext_hash = extf.external_ref_hash(ext_ref)
            fkey = cache_key(
                node_type="feature", operator_id="frozen_factor_values", operator_version="1",
                effective_params={
                    "external_factor": ext_ref, "external_ref_hash": ext_hash,
                    "source_expression": meta.get("expression"),
                    "missing_policy": "drop", "adjustment": data["adjustment"],
                    "window_mode": "trading_days",
                },
                input_artifact_ids=[data_key], data_version=data_version,
                code_fingerprint=component_fp["engine"], adjustment_version=adjustment_version,
            )
            feature_keys[fname] = fkey
            feature_datasets[fname] = {"stock_bars"}
            add_node(
                f"feature.{fname}", "frozen_factor_values", "external/frozen_factor",
                inputs={"panel": data_node_id, "external_factor": f"external:{ext_ref.get('research_id')}/{ext_ref.get('factor_id')}@{ext_ref.get('factor_version')}"},
                outputs={f"feature.{fname}": "daily->signal matrix"},
                deps=[data_node_id],
                effective_params={
                    "external_factor": ext_ref, "external_ref_hash": ext_hash,
                    "expression": meta.get("expression"),
                    "provenance": meta.get("provenance") or {},
                    "time_dependency": meta.get("time_dependency") or {},
                    "missing_policy": "drop", "adjustment": data["adjustment"],
                },
                key=fkey, data_deps=sorted(feature_datasets[fname]),
                quality_requirements=["no_lookahead", "truncation_test", "data_coverage"],
                estimated_resources={"relative": "low", "memory_mb": 300, "note": "frozen external factor values loaded and hash-verified"},
                description=f"feature {fname}: frozen external factor {ext_ref.get('factor_id')}@{ext_ref.get('factor_version')} (content={str(ext_ref.get('content_hash') or '')[:12]})",
            )
            continue
        expanded = meta.get("expanded_ast") or meta["ast"]
        deps_ds = _ast_datasets(expanded)
        deps_for_key = [data_key]
        for ref in meta.get("referenced_features") or []:
            if ref in feature_keys:
                deps_for_key.append(feature_keys[ref])
            if ref in feature_datasets:
                deps_ds |= feature_datasets[ref]
        if meta.get("external_features"):
            deps_ds |= {"stock_bars"}
        fkey = cache_key(
            node_type="feature", operator_id="factor_expression", operator_version=ex.EXPRESSION_VERSION,
            effective_params={
                "expression_ast": expanded, "expression_hash": expression_hash(expanded),
                "source_expression": meta["expression"],
                "missing_policy": "drop", "adjustment": data["adjustment"],
                "window_mode": "trading_days",
            },
            input_artifact_ids=sorted(set(deps_for_key)), data_version=data_version,
            code_fingerprint=component_fp["expression"], adjustment_version=adjustment_version,
        )
        feature_keys[fname] = fkey
        feature_datasets[fname] = deps_ds
        add_node(
            f"feature.{fname}", "factor_expression", "time_series/cross_section/arithmetic",
            inputs={"panel": data_node_id}, outputs={f"feature.{fname}": "daily->signal matrix"},
            deps=[data_node_id, *(f"feature.{r}" for r in (meta.get("referenced_features") or []) if r in feature_keys)],
            effective_params={
                "expression": meta["expression"], "expanded_expression": meta.get("expanded_expression", meta["expression"]),
                "ast": meta["ast"], "expanded_ast": expanded, "deps": meta["deps"],
                "referenced_features": meta.get("referenced_features") or [],
                "provenance": meta.get("provenance") or {},
                "time_dependency": meta.get("time_dependency") or {},
                "missing_policy": "drop", "adjustment": data["adjustment"],
            },
            key=fkey, data_deps=sorted(deps_ds),
            quality_requirements=["no_lookahead", "truncation_test", "data_coverage"],
            estimated_resources={"relative": "high", "memory_mb": 900, "note": "daily panel expression evaluated once, cached"},
            description=f"feature {fname}: {meta['expression']}",
        )
    # ----- transformation nodes
    transform_keys: dict[str, str] = {}
    for t in sp["transformations"]:
        input_name = t["input"]
        if input_name in feature_keys:
            in_key = feature_keys[input_name]
        elif input_name in transform_keys:
            in_key = transform_keys[input_name]
        else:
            raise CompileError(f"transformation {t['output']}: unknown input {input_name!r}", code="E_INVALID_SPEC")
        tparams = {k: v for k, v in t.items() if k not in ("input", "output", "description")}
        tkey = cache_key(
            node_type="transform", operator_id=t["op"], operator_version="1",
            effective_params={"params": tparams, "input": input_name, "schedule_signature": schedule_signature, "universe": universe_signature, "periods": period_signature},
            input_artifact_ids=[in_key, data_key], data_version=data_version,
            code_fingerprint=component_code_fingerprint("transform"), adjustment_version=adjustment_version,
        )
        transform_keys[t["output"]] = tkey
        tds: set[str] = set(feature_datasets.get(input_name, set()))
        if t.get("include_industry"):
            tds.add("industry_csrc")
        for c in t.get("controls", []):
            if c in ex.FIELDS:
                tds.update(ex.FIELDS[c].deps)
            elif c in feature_datasets:
                tds |= feature_datasets[c]
        in_node = f"feature.{input_name}" if input_name in feature_keys else f"transform.{input_name}"
        add_node(
            f"transform.{t['output']}", t["op"], "cross_section",
            inputs={f"transform.{t['output']}": in_node}, outputs={t["output"]: "signal matrix"},
            deps=[in_node, data_node_id], effective_params=tparams,
            key=tkey, data_deps=sorted(tds),
            quality_requirements=["no_lookahead", "truncation_test", "pit_availability"],
            estimated_resources={"relative": "high", "memory_mb": 800},
            description=f"transformation {t['output']} = {t['op']}({input_name})",
        )
    def _feature_node_key(name: str) -> str:
        if name in feature_keys:
            return feature_keys[name]
        if name in transform_keys:
            return transform_keys[name]
        raise CompileError(f"unknown feature {name!r}", code="E_INVALID_SPEC")

    def _feature_node_id(name: str) -> str:
        return f"feature.{name}" if name in feature_keys else f"transform.{name}"

    # ----- universe nodes
    un = sp["universe"]
    univ_deps: list[str] = [data_node_id]
    active_univ: list[str] = []
    def add_univ(node_id: str, op_id: str, params: dict[str, Any], ds: list[str], desc: str) -> None:
        nonlocal univ_deps
        k = cache_key(
            node_type="universe", operator_id=op_id, operator_version="1",
            effective_params=params, input_artifact_ids=[data_key], data_version=data_version,
            code_fingerprint=component_fp["engine"],
        )
        add_node(node_id, op_id, "universe", inputs={"universe": data_node_id}, outputs={node_id: "mask"}, deps=[data_node_id], effective_params=params, key=k, data_deps=ds, quality_requirements=["survivorship", "selection"], description=desc)
        active_univ.append(node_id)
        univ_deps.append(node_id)
    add_univ("universe.filter_market", "filter_market", {"markets": un["markets"], "boards": un["boards"]}, ["stock_list"], "filter exchanges/boards")
    if un["exclude_st"]:
        add_univ("universe.filter_st", "filter_st", {"exclude_st": un["exclude_st"], "st_mode": un["st_mode"]}, ["st_status", "trading_status_history"], "exclude known ST; unknown policy labelled")
    if un["exclude_suspended"] or un["exclude_zero_volume"]:
        add_univ("universe.filter_suspended", "filter_suspended", {"exclude_suspended": un["exclude_suspended"], "exclude_zero_volume": un["exclude_zero_volume"]}, ["stock_bars"], "exclude suspended/zero-volume")
    if un["min_listing_days"] > 0 or un["max_listing_days"] > 0:
        add_univ("universe.filter_listing_age", "filter_listing_age", {"min_listing_days": un["min_listing_days"], "max_listing_days": un["max_listing_days"]}, ["stock_list", "trade_calendar"], "listing age filter")
    if un["min_price"] > 0 or un["min_avg_amount_20"] > 0:
        add_univ("universe.filter_liquidity", "filter_liquidity", {"min_price": un["min_price"], "min_avg_amount_20": un["min_avg_amount_20"]}, ["stock_bars"], "price/liquidity filter")
    if un["min_market_cap"] > 0 or un["max_market_cap"] > 0:
        add_univ("universe.filter_market_cap", "filter_market_cap", {"min_market_cap": un["min_market_cap"], "max_market_cap": un["max_market_cap"]}, ["stock_bars", "share_capital"], "selection-layer market cap bounds")
    inter_deps = list(active_univ) if active_univ else [data_node_id]
    inter_key = cache_key(
        node_type="universe_intersection", operator_id="intersection", operator_version="1",
        effective_params={"filters": active_univ}, input_artifact_ids=[nodes[n]["cache_key"] for n in active_univ] or [data_key],
        data_version=data_version, code_fingerprint=component_fp["engine"],
    )
    add_node("universe.intersection", "intersection", "universe", inputs={"masks": active_univ}, outputs={"mask": "eligibility mask"}, deps=inter_deps, effective_params={"filters": active_univ}, key=inter_key, data_deps=["stock_bars", "stock_list"], quality_requirements=["survivorship", "selection"], description="intersection of active universe filters")
    universe_node_id = "universe.intersection"

    # ----- signal nodes
    signal_nodes: dict[str, str] = {}
    seen_sig: set[tuple[str, str]] = set()
    for sname, s in sp["signals"].items():
        if s.get("alias_of"):
            # alias entry (primary generated from named signal): map primary to source signal node
            continue
        feat = s["feature"]
        if (feat, s["direction"]) in seen_sig:
            continue
        seen_sig.add((feat, s["direction"]))
        fn_key = _feature_node_key(feat)
        skey = cache_key(
            node_type="signal", operator_id="signal_binding", operator_version="1",
            effective_params={"feature": feat, "direction": s["direction"]},
            input_artifact_ids=[fn_key, data_key], data_version=data_version,
            code_fingerprint=component_fp["expression"],
        )
        node_id = f"signal.{sname}"
        add_node(node_id, "signal_binding", "signal", inputs={"feature": _feature_node_id(feat)}, outputs={node_id: "signal values+order"}, deps=[_feature_node_id(feat), data_node_id], effective_params={"feature": feat, "direction": s["direction"]}, key=skey, data_deps=sorted(feature_datasets.get(feat, {"stock_bars"})), quality_requirements=["no_lookahead"], description=f"signal {sname}: {feat} ({s['direction']})")
        signal_nodes[sname] = node_id
    primary = sp["signals"].get("primary")
    if primary is None:
        raise CompileError("spec.signals requires a primary signal", code="E_INVALID_SPEC")
    if primary.get("alias_of"):
        src = primary["alias_of"]
        primary_node = signal_nodes.get(src) or next(iter(signal_nodes.values()))
        primary_feature = primary["feature"]
    else:
        primary_node = signal_nodes.get("primary") or next(iter(signal_nodes.values()))
        primary_feature = primary["feature"]
    primary_node_key = nodes[primary_node]["cache_key"]

    # ----- experiment nodes (expansion computed above)
    exp_nodes: list[str] = []
    exp_cache_preview: dict[str, Any] = {}
    for entry in expansion["experiments"]:
        eff = entry["effective_spec"]
        eff_primary = eff["spec"]["signals"].get("primary") or next(iter(eff["spec"]["signals"].values()))
        eff_feat = eff_primary["feature"]
        eff_dir = eff_primary["direction"]
        eff_fn_key = _feature_node_key(eff_feat)
        eff_signal_key = cache_key(
            node_type="signal", operator_id="signal_binding", operator_version="1",
            effective_params={"feature": eff_feat, "direction": eff_dir},
            input_artifact_ids=[eff_fn_key, data_key], data_version=data_version,
            code_fingerprint=component_fp["expression"],
        )
        eff_fn_node = _feature_node_id(eff_feat)
        eff_primary_node = signal_nodes.get("primary") if eff_feat == primary_feature else next((sid for _sname, sid in signal_nodes.items() if nodes[sid]["effective_params"].get("feature") == eff_feat and nodes[sid]["effective_params"].get("direction") == eff_dir), None)
        ekey = experiment_cache_key(eff, entry["period"], eff_signal_key, data_key)
        node_id = f"experiment.{entry['experiment_id']}"
        add_node(
            node_id, "backtest_single_factor", "execution", inputs={"signal": eff_signal_key, "universe": universe_node_id},
            outputs={f"{node_id}.nav": "daily NAV/trades frame", f"{node_id}.metrics": "metrics json"},
            deps=[d for d in dict.fromkeys([eff_fn_node, universe_node_id, data_node_id, *( [eff_primary_node] if eff_primary_node else [])])],
            effective_params={
                "experiment_id": entry["experiment_id"], "name": entry["name"], "source": entry["source"],
                "period": entry["period"],
                "universe": eff["spec"]["universe"], "portfolio": eff["spec"]["portfolio"],
                "execution": eff["spec"]["execution"], "costs": eff["spec"]["costs"],
                "signals": {k: {"feature": v["feature"], "direction": v["direction"]} for k, v in eff["spec"]["signals"].items() if not v.get("alias_of")},
                "random_seed": eff["spec"]["resources"]["random_seed"],
            },
            key=ekey, data_deps=semantic["required_datasets"],
            quality_requirements=["no_lookahead", "target_vs_actual", "transaction_cost", "tradability", "delisting", "corporate_actions"],
            estimated_resources={"relative": "medium", "n_backtests": 1, "memory_mb": 500},
            description=f"backtest experiment {entry['name']} [{entry['period']['name']}]",
        )
        exp_nodes.append(node_id)
        exp_cache_preview[entry["experiment_id"]] = ekey
    if lineage is not None and exp_nodes:
        cache_hits = sum(1 for k in exp_cache_preview.values() if lineage.lookup_node(k) is not None)
        expansion["stats"]["n_cache_reusable"] = cache_hits
        expansion["stats"]["n_cache_miss"] = len(exp_nodes) - cache_hits
        expansion["cache_preview_source"] = "lineage"

    # ----- analytics nodes
    stats_set = set(sp["statistics"])
    analytics_nodes: list[str] = []
    _feat_set = {s["feature"] for s in sp["signals"].values() if not s.get("alias_of")}
    for _exp in expansion.get("experiments", []):
        for _sig in ((_exp.get("effective_params") or {}).get("signals") or {}).values():
            if isinstance(_sig, dict) and _sig.get("feature"):
                _feat_set.add(str(_sig["feature"]))
    features_for_analytics = sorted(_feat_set or {sp["signals"]["primary"]["feature"]})
    fnode_by_name = {f: _feature_node_id(f) for f in features_for_analytics}
    if "rank_ic" in stats_set or "ic" in stats_set or "icir" in stats_set or "hac_t" in stats_set:
        for f in features_for_analytics:
            fn = fnode_by_name[f]
            ikey = cache_key(
                node_type="analytics_ic", operator_id="rank_ic", operator_version="1",
                effective_params={"feature": f, "horizon": data["label_horizon"], "hac_lag": 4, "sample": "weekly", "universe": universe_signature, "periods": period_signature},
                input_artifact_ids=[nodes[fn]["cache_key"], data_key, nodes[universe_node_id]["cache_key"]], data_version=data_version,
                code_fingerprint=component_fp["analytics"],
            )
            nid = f"analytics.ic.{f}"
            add_node(nid, "rank_ic", "analytics", inputs={"feature": fn, "forward_returns": data_node_id}, outputs={"ic": "json"}, deps=[fn, data_node_id], effective_params={"feature": f, "horizon": data["label_horizon"], "hac_lag": 4, "min_names": 30}, key=ikey, data_deps=sorted(feature_datasets.get(f, {"stock_bars"})), quality_requirements=["label_leakage", "pit_availability"], estimated_resources={"relative": "low"}, description=f"rank IC / ICIR / HAC for {f}")
            analytics_nodes.append(nid)
    if "quantile_analysis" in stats_set:
        for f in features_for_analytics:
            fn = fnode_by_name[f]
            qkey = cache_key(
                node_type="analytics_quantile", operator_id="quantile_analysis", operator_version="1",
                effective_params={"feature": f, "horizon": data["label_horizon"], "n_groups": 10, "universe": universe_signature, "periods": period_signature},
                input_artifact_ids=[nodes[fn]["cache_key"], data_key, nodes[universe_node_id]["cache_key"]], data_version=data_version,
                code_fingerprint=component_fp["analytics"],
            )
            nid = f"analytics.quantile.{f}"
            add_node(nid, "quantile_analysis", "analytics", inputs={"feature": fn, "forward_returns": data_node_id}, outputs={"quantiles": "json"}, deps=[fn, data_node_id], effective_params={"feature": f, "horizon": data["label_horizon"], "n_groups": 10, "min_names": 50}, key=qkey, data_deps=sorted(feature_datasets.get(f, {"stock_bars"})), quality_requirements=["label_leakage"], estimated_resources={"relative": "low"}, description=f"quantile analysis for {f}")
            analytics_nodes.append(nid)
    if sp["attribution"].get("enabled"):
        akey = cache_key(
            node_type="analytics_attribution", operator_id="attribution", operator_version="1",
            effective_params={"attribution": sp["attribution"], "universe": universe_signature, "periods": period_signature}, input_artifact_ids=[nodes[n]["cache_key"] for n in exp_nodes][:1] + [primary_node_key, data_key, nodes[universe_node_id]["cache_key"]],
            data_version=data_version, code_fingerprint=component_fp["analytics"],
        )
        nid = "analytics.attribution"
        add_node(nid, "attribution", "analytics", inputs={"experiments": exp_nodes, "features": primary_node_key}, outputs={"attribution": "json"}, deps=[*exp_nodes[:1], primary_node, data_node_id], effective_params=sp["attribution"], key=akey, data_deps=["stock_bars", "share_capital", "industry_csrc"], quality_requirements=["pit_availability"], estimated_resources={"relative": "medium"}, description="style/industry/specific attribution")
        analytics_nodes.append(nid)
    if "capacity" in stats_set:
        ckey = cache_key(
            node_type="analytics_capacity", operator_id="capacity", operator_version="1",
            effective_params={"scope": "experiments"}, input_artifact_ids=[nodes[n]["cache_key"] for n in exp_nodes] or [data_key],
            data_version=data_version, code_fingerprint=component_fp["analytics"],
        )
        nid = "analytics.capacity"
        add_node(nid, "capacity", "analytics", inputs={"experiments": exp_nodes}, outputs={"capacity": "json"}, deps=list(exp_nodes) or [data_node_id], effective_params={"scope": "model_conditional"}, key=ckey, data_deps=["stock_bars"], quality_requirements=["capacity"], estimated_resources={"relative": "low"}, description="model-conditional capacity diagnostic")
        analytics_nodes.append(nid)

    # ----- benchmark nodes
    bench_nodes: list[str] = []
    match_specs: dict[str, dict[str, Any]] = {}
    for bi, b in enumerate(sp["benchmarks"]):
        bname = b["name"]
        bparams = b["params"]
        if bname in ("deterministic_nearest_match", "randomized_matched_sampling"):
            bkey = cache_key(
                node_type="benchmark_matched_random", operator_id="matched_random", operator_version="1",
                effective_params={"name": bname, **bparams, "periods": period_signature, "target_feature": bparams.get("target_feature") or primary_feature, "universe": universe_signature, "portfolio": sp["portfolio"]},
                input_artifact_ids=[primary_node_key, data_key], data_version=data_version,
                code_fingerprint=component_fp["analytics"], seed=int(bparams.get("seed", 0)),
                adjustment_version=adjustment_version,
            )
            nid = f"benchmark.{bname}.{bi}"
            add_node(nid, "matched_random", "analytics", inputs={"signal": primary_node_key, "match_variables": data_node_id}, outputs={nid: "selections+diagnostics+nav"}, deps=[primary_node, data_node_id], effective_params={"name": bname, **bparams, "target_feature": bparams.get("target_feature") or primary_feature}, key=bkey, data_deps=["stock_bars", "share_capital", "industry_csrc"], quality_requirements=["selection"], estimated_resources={"relative": "medium"}, description=f"matched random control ({bname})")
            match_specs[nid] = {"name": bname, "params": bparams, "node_id": nid}
        else:
            bkey = cache_key(
                node_type="benchmark", operator_id="load_benchmark", operator_version="1",
                effective_params={
                    "name": bname, **bparams, "periods": period_signature, "universe": universe_signature,
                    **({"rebalance": str(sp["portfolio"]["rebalance"]), "rebalance_every_n": int(sp["portfolio"].get("rebalance_every_n", 5))} if bname == "theoretical_equal_weight" else {}),
                    **({"execution": sp["execution"], "costs": sp["costs"], "portfolio": sp["portfolio"]} if bname in ("random_top_n", "tradable_equal_weight") else {}),
                },
                input_artifact_ids=[data_key], data_version=data_version,
                code_fingerprint=component_fp["engine"], seed=int(bparams.get("seed", 0)) if "seed" in bparams else None,
            )
            nid = f"benchmark.{bname}.{bi}"
            add_node(nid, "load_benchmark", "analytics", inputs={"data": data_node_id}, outputs={nid: "daily nav series+metrics"}, deps=[data_node_id], effective_params={"name": bname, **bparams, "periods": sp["experiments"]["periods"]}, key=bkey, data_deps=["stock_bars", "adj_factors", "stock_dividends", "trade_calendar", "index_bars"], quality_requirements=["benchmark_audit"], estimated_resources={"relative": "medium"}, description=f"benchmark {bname}")
        bench_nodes.append(nid)

    # ----- validation nodes
    validation_nodes: list[str] = []
    if sp["validation"].get("truncation_test"):
        tkey = cache_key(
            node_type="validation_truncation", operator_id="truncation_test", operator_version="1",
            effective_params={"features": {k: v["ast"] for k, v in sp["features"].items()}, "cutoff_fraction": 0.5},
            input_artifact_ids=[data_key] + [feature_keys[k] for k in sorted(feature_keys)], data_version=data_version,
            code_fingerprint=component_fp["validation"],
        )
        nid = "validation.truncation_test"
        add_node(nid, "truncation_test", "validation", inputs={"features": sorted(feature_keys)}, outputs={nid: "passed/evidence"}, deps=[data_node_id, *[f"feature.{k}" for k in sorted(feature_keys)]], effective_params={"cutoff_fraction": 0.5}, key=tkey, data_deps=["stock_bars"], quality_requirements=["look_ahead"], estimated_resources={"relative": "high", "note": "re-evaluates features on truncated panel"}, description="anti-lookahead truncation invariance test")
        validation_nodes.append(nid)
    if "bias_audit" in stats_set or "all" in sp["quality_gates"] or any(isinstance(g, str) and g != "all" for g in sp["quality_gates"]):
        vkey = cache_key(
            node_type="validation_bias_audit", operator_id="bias_audit", operator_version="1",
            effective_params={"universe": sp["universe"], "markets": data["markets"]},
            input_artifact_ids=[data_key, universe_node_id], data_version=data_version,
            code_fingerprint=component_fp["validation"],
        )
        nid = "validation.bias_audit"
        add_node(nid, "bias_audit", "validation", inputs={"panel": data_node_id, "universe": universe_node_id}, outputs={nid: "audit json"}, deps=[data_node_id, universe_node_id], effective_params={"universe_mode": sp["universe"]["st_mode"]}, key=vkey, data_deps=["stock_bars", "stock_list", "share_capital", "float_shares_daily"], quality_requirements=["survivorship", "look_ahead"], estimated_resources={"relative": "medium"}, description="unified bias audit")
        validation_nodes.append(nid)
    # multi-factor analytics multiple testing
    if "multiple_testing" in stats_set:
        mkey = cache_key(
            node_type="analytics_multiple_testing", operator_id="multiple_testing", operator_version="1",
            effective_params={"family": "experiments+ic", "alpha": 0.05},
            input_artifact_ids=[nodes[n]["cache_key"] for n in analytics_nodes] + [nodes[n]["cache_key"] for n in exp_nodes],
            data_version=data_version, code_fingerprint=component_fp["analytics"],
        )
        nid = "analytics.multiple_testing"
        add_node(nid, "multiple_testing", "analytics", inputs={"p_values": analytics_nodes + exp_nodes}, outputs={"q_values": "json"}, deps=list(analytics_nodes) + list(exp_nodes), effective_params={"alpha": 0.05}, key=mkey, data_deps=["stock_bars"], quality_requirements=["multiple_testing"], estimated_resources={"relative": "low"}, description="BH-FDR across the experiment family")
        analytics_nodes.append(nid)

    # ----- quality gate, report, memory
    qg_params = {"quality_gates": sp["quality_gates"], "research_stage": sp["research_stage"], "acceptance_criteria": sp["acceptance_criteria"], "rejection_criteria": sp["rejection_criteria"]}
    qg_key = cache_key(
        node_type="validation_quality_gate", operator_id="quality_gate", operator_version="1",
        effective_params=qg_params,
        input_artifact_ids=[nodes[n]["cache_key"] for n in [*exp_nodes, *analytics_nodes, *bench_nodes, *validation_nodes]],
        data_version=data_version, code_fingerprint=component_fp["validation"],
    )
    add_node("validation.quality_gate", "quality_gate", "validation", inputs={"experiments": exp_nodes, "analytics": analytics_nodes, "benchmarks": bench_nodes, "validation": validation_nodes}, outputs={"gate": "json"}, deps=[*exp_nodes, *analytics_nodes, *bench_nodes, *validation_nodes], effective_params=qg_params, key=qg_key, data_deps=["stock_bars"], quality_requirements=["quality_gate"], estimated_resources={"relative": "low"}, description="quality gate + acceptance/rejection evaluation")
    report_params = {"reporting": sp["reporting"], "metadata": spec["metadata"]}
    rkey = cache_key(
        node_type="report", operator_id="report", operator_version="1",
        effective_params=report_params,
        input_artifact_ids=[qg_key, *[nodes[n]["cache_key"] for n in [*exp_nodes, *analytics_nodes, *bench_nodes]], nodes[primary_node]["cache_key"]],
        data_version=data_version, code_fingerprint=component_fp["report"],
    )
    add_node("report", "report", "reporting", inputs={"quality_gate": "validation.quality_gate", "experiments": exp_nodes}, outputs={"report": "html/markdown/json"}, deps=["validation.quality_gate", *exp_nodes, *bench_nodes, *analytics_nodes], effective_params=report_params, key=rkey, data_deps=[], quality_requirements=["report_determinism"], estimated_resources={"relative": "low"}, description="deterministic generic report")
    mkey = cache_key(
        node_type="memory", operator_id="memory", operator_version="1",
        effective_params={"metadata": spec["metadata"], "research_stage": sp["research_stage"]},
        input_artifact_ids=[rkey], data_version=data_version, code_fingerprint=component_fp["report"],
    )
    add_node("memory", "memory", "reporting", inputs={"report": "report"}, outputs={"memory": "memory item"}, deps=["report"], effective_params={"source_key": f"phase4_1:{spec['metadata']['id']}"}, key=mkey, data_deps=[], quality_requirements=[], estimated_resources={"relative": "low"}, description="write conclusion into research memory")

    # topological order (deterministic: Kahn with lexical tie-break)
    order = _topo_order(nodes)
    if len(order) != len(nodes):
        raise CompileError("dependency cycle detected in compiled plan", code="E_INVALID_SPEC")

    # parameter binding trace
    bindings = sv2.parameter_consumers(spec)
    for row in bindings:
        row["consuming_node"] = _match_node(row.get("consuming_operator", ""), nodes)

    plan: dict[str, Any] = {
        "api_version": sv2.API_VERSION,
        "kind": "ExecutionPlan",
        "plan_version": PLAN_VERSION,
        "research_id": spec["metadata"]["id"],
        "research_name": spec["metadata"]["name"],
        "research_version": spec["metadata"]["version"],
        "research_stage": sp["research_stage"],
        "data_version": data_version,
        "spec": spec,
        "spec_hash": sv2.spec_hash(spec),
        "stages": {
            "parse": {"ok": True},
            "schema_validation": {"ok": True},
            "semantic_validation": {"ok": True, "warnings": semantic["warnings"], "max_daily_lookback": semantic["max_daily_lookback"], "required_warmup_calendar_days": semantic["required_warmup_calendar_days"]},
            "capability_resolution": {
                "ok": True,
                "referenced_operators": semantic["referenced_operators"],
                "unavailable_referenced": [],
            },
            "data_dependency_resolution": {
                "ok": True,
                "required_datasets": semantic["required_datasets"],
                "dataset_status": semantic["dataset_status"],
            },
            "experiment_expansion": {
                "type": expansion["type"],
                "periods": expansion["periods"],
                "stats": expansion["stats"],
                "n_experiments": len(expansion["experiments"]),
                "experiment_ids": [e["experiment_id"] for e in expansion["experiments"]],
                "unrun": expansion["unrun"],
            },
            "dag_construction": {"ok": True, "n_nodes": len(nodes)},
            "execution_plan": {"ok": True, "order": order},
        },
        "capability_resolution": {
            "referenced_operators": semantic["referenced_operators"],
            "component_fingerprints": component_fp,
        },
        "data_dependencies": {
            "required_datasets": semantic["required_datasets"],
            "dataset_status": semantic["dataset_status"],
        },
        "experiment_plan": {
            "type": expansion["type"],
            "periods": expansion["periods"],
            "experiments": [
                {
                    "experiment_id": e["experiment_id"],
                    "name": e["name"],
                    "source": e["source"],
                    "parameter": e.get("parameter"),
                    "value": e.get("value"),
                    "overrides": e["overrides"],
                    "period": e["period"],
                    "spec_hash": e["spec_hash"],
                    "effective_params": e["effective_params"],
                }
                for e in expansion["experiments"]
            ],
            "unrun": expansion["unrun"],
            "stats": expansion["stats"],
        },
        "parameter_bindings": bindings,
        "nodes": [nodes[n] for n in order],
        "node_index": {n: nodes[n] for n in order},
        "order": order,
        "outputs": {
            "experiments": exp_nodes,
            "analytics": analytics_nodes,
            "benchmarks": bench_nodes,
            "validation": validation_nodes,
            "quality_gate": "validation.quality_gate",
            "report": "report",
            "memory": "memory",
        },
        "artifacts_dir_rel": f"research/phase4_1/{spec['metadata']['id']}",
    }
    plan["plan_hash"] = _plan_hash(plan)
    return plan


def _check_unused_references(spec: dict[str, Any], expansion: dict[str, Any]) -> None:
    sp = spec["spec"]
    features = set(sp["features"])
    transforms = {t["output"]: t for t in sp["transformations"]}
    outputs = features | set(transforms)
    used_outputs: set[str] = set()
    for s in sp["signals"].values():
        used_outputs.add(s["feature"])
    for exp in expansion.get("experiments", []):
        for s in ((exp.get("effective_params") or {}).get("signals") or {}).values():
            if isinstance(s, dict) and s.get("feature"):
                used_outputs.add(str(s["feature"]))
    for b in sp["benchmarks"]:
        tf = (b.get("params") or {}).get("target_feature")
        if tf:
            used_outputs.add(str(tf))
        for mv in (b.get("params") or {}).get("match_variables") or []:
            if mv in outputs:
                used_outputs.add(str(mv))
    for c in sp["attribution"].get("style_controls") or []:
        if c in outputs:
            used_outputs.add(c)
    # unresolved feature references in signals/benchmarks
    bad = sorted(u for u in used_outputs if u not in outputs)
    if bad:
        raise sv2.ResearchSpecV2Error(
            "unused/unknown feature reference(s): " + ", ".join(bad),
            errors=[f"unknown feature reference(s): {bad}"],
        )
    changed = True
    used_features = {u for u in used_outputs if u in features}
    used_transforms = {u for u in used_outputs if u in transforms}
    while changed:
        changed = False
        for tout in list(used_transforms):
            t = transforms[tout]
            refs = [t["input"], *[c for c in (t.get("controls") or []) if c in outputs]]
            for r in refs:
                if r in features and r not in used_features:
                    used_features.add(r)
                    changed = True
                if r in transforms and r not in used_transforms:
                    used_transforms.add(r)
                    changed = True
        # features referenced by other features are part of the computation graph
        for fname in list(used_features):
            for r in (sp["features"].get(fname) or {}).get("referenced_features") or []:
                if r in features and r not in used_features:
                    used_features.add(r)
                    changed = True
    unused_features = sorted(features - used_features)
    unused_transforms = sorted(set(transforms) - used_transforms)
    if unused_features or unused_transforms:
        parts = []
        if unused_features:
            parts.append(f"unused feature definition(s): {unused_features}")
        if unused_transforms:
            parts.append(f"unused transformation output(s): {unused_transforms}")
        msg = "; ".join(parts)
        raise sv2.ResearchSpecV2Error(msg, errors=[msg])


def _schedule_signature(sp: dict[str, Any], expansion: dict[str, Any]) -> list[dict[str, Any]]:
    sig = []
    for per in expansion.get("periods", []):
        freqs = set()
        for e in expansion.get("experiments", []):
            if e["period"]["name"] == per["name"]:
                pf = (e.get("effective_params") or {}).get("portfolio") or {}
                freqs.add((str(pf.get("rebalance", "weekly")), int(pf.get("rebalance_every_n", 5))))
        if not freqs:
            pf = sp.get("portfolio") or {}
            freqs.add((str(pf.get("rebalance", "weekly")), int(pf.get("rebalance_every_n", 5))))
        for freq, every_n in sorted(freqs):
            sig.append({"period": per["name"], "start": per["start"], "end": per["end"], "rebalance": freq, "every_n": every_n})
        sig.append({"period": per["name"], "start": per["start"], "end": per["end"], "rebalance": "weekly", "every_n": 5, "role": "analytics"})
    return sorted(sig, key=lambda x: (x["period"], x["rebalance"], x["every_n"], x.get("role", "")))


def _match_node(consuming_operator: str, nodes: dict[str, Any]) -> str:
    op_map = {
        "load_market_data": "data.load_market_data",
        "factor expression evaluator": "feature.* / transform.*",
        "cross_section transformation": "transform.*",
        "experiment expander": "experiment.*",
        "benchmark operators": "benchmark.*",
        "analytics operators": "analytics.*",
        "quality_gate": "validation.quality_gate",
        "report": "report",
        "validation": "validation.*",
    }
    for k, v in op_map.items():
        if consuming_operator.startswith(k):
            return v
    head = consuming_operator.split(" / ")[0].strip()
    if head.startswith("filter_") or head == "intersection":
        return "universe.*"
    if head in ("top_n", "bottom_n", "quantile_select", "equal_weight", "turnover_constraint", "position_limit", "rebalance", "next_open_execution", "transaction_cost", "liquidity_constraint", "slippage", "market_impact", "delisting_settlement"):
        return "experiment.*"
    if head in ("load_benchmark", "matched_random"):
        return "benchmark.*"
    # operator name in node operator ids
    for nid, node in nodes.items():
        if node["operator_id"] == consuming_operator:
            return nid
    return "engine (metadata/annotation; no computation)"


def _topo_order(nodes: dict[str, dict[str, Any]]) -> list[str]:
    indeg = {n: len(set(node["deps"])) for n, node in nodes.items()}
    children: dict[str, list[str]] = {n: [] for n in nodes}
    for n, node in nodes.items():
        for d in set(node["deps"]):
            if d not in nodes:
                raise CompileError(f"node {n} depends on unknown node {d}", code="E_COMPILE_ERROR")
            children[d].append(n)
    ready = sorted([n for n, deg in indeg.items() if deg == 0])
    order: list[str] = []
    while ready:
        cur = ready.pop(0)
        order.append(cur)
        for ch in children[cur]:
            indeg[ch] -= 1
            if indeg[ch] == 0:
                ready.append(ch)
        ready.sort()
    return order


def _plan_hash(plan: dict[str, Any]) -> str:
    node_semantics = [
        {k: v for k, v in node.items() if k != "cache_key"}
        for node in plan["nodes"]
    ]
    payload = {
        "api_version": plan["api_version"],
        "plan_version": plan["plan_version"],
        "research_id": plan["research_id"],
        "spec_hash": plan["spec_hash"],
        "data_version": plan["data_version"],
        "order": plan["order"],
        "nodes": node_semantics,
        "experiment_plan": {
            "experiments": plan["experiment_plan"]["experiments"],
            "periods": plan["experiment_plan"]["periods"],
            "type": plan["experiment_plan"]["type"],
        },
        "parameter_bindings": plan["parameter_bindings"],
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    import hashlib

    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def explain_plan(plan: dict[str, Any]) -> str:
    lines: list[str] = []
    st = plan["stages"]
    lines.append(f"Research: {plan['research_id']} / {plan['research_name']} (v{plan['research_version']}, {plan['research_stage']})")
    lines.append(f"Spec hash: {plan['spec_hash']}   Plan hash: {plan['plan_hash']}   Data version: {plan['data_version']}")
    lines.append("")
    lines.append("Compiler stages:")
    for name in ("parse", "schema_validation", "semantic_validation", "capability_resolution", "data_dependency_resolution", "experiment_expansion", "dag_construction", "execution_plan"):
        s = st.get(name, {})
        extra = ""
        if name == "semantic_validation":
            extra = f" max_lookback={s.get('max_daily_lookback')} required_warmup={s.get('required_warmup_calendar_days')}"
        elif name == "experiment_expansion":
            stats = s.get("stats", {})
            extra = f" unique={stats.get('n_unique')} planned_raw={stats.get('n_planned_raw')} duplicates={stats.get('n_duplicates')} cache_reusable={stats.get('n_cache_reusable')}"
        elif name == "dag_construction":
            extra = f" n_nodes={s.get('n_nodes')}"
        lines.append(f"  [{ 'OK' if s.get('ok', True) else 'FAIL' }] {name}{extra}")
    lines.append("")
    lines.append("Data dependencies: " + ", ".join(plan["data_dependencies"]["required_datasets"]))
    lines.append("Capabilities: " + ", ".join(plan["capability_resolution"]["referenced_operators"]))
    lines.append("")
    ep = plan["experiment_plan"]
    lines.append(f"Experiments ({ep['type']}): {len(ep['experiments'])} scheduled")
    for e in ep["experiments"]:
        lines.append(f"  - {e['experiment_id']} {e['name']} [{e['period']['name']}: {e['period']['start']}..{e['period']['end']}] source={e['source']}")
    if ep["unrun"]:
        lines.append(f"  unrun due to budget: {len(ep['unrun'])}")
    lines.append("")
    lines.append("DAG nodes:")
    for node in plan["nodes"]:
        deps = ", ".join(node["deps"]) or "-"
        lines.append(
            f"  {node['node_id']}  op={node['operator_id']}@{node['operator_version']}  "
            f"deps=[{deps}]  cache={node['cache_key'][:12]}..  data=[{','.join(node['data_deps'])}]"
        )
    lines.append("")
    lines.append("Parameter binding trace (config field -> consuming operator -> node):")
    for b in plan["parameter_bindings"]:
        path = b["path"]
        val = b.get("value")
        if isinstance(val, (dict, list)):
            txt = json.dumps(val, ensure_ascii=False, default=str)
            if len(txt) > 80:
                txt = txt[:77] + "..."
        else:
            txt = str(val)
        lines.append(f"  {path} = {txt}  ->  {b['consuming_operator']} [{b.get('consuming_node')}]")
    return "\n".join(lines)


__all__ = [
    "CompileError",
    "PLAN_VERSION",
    "compile_spec_v2",
    "experiment_cache_key",
    "explain_plan",
    "validate_semantics",
]
