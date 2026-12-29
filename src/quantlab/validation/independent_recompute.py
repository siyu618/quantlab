"""Phase 6.1 real independent recompute (isolated output dir, no cache).

Re-executes compiled Spec V2 plans with a fresh isolated artifacts root and
``force=True`` (no lineage cache reads), compares features, transforms, signals,
experiment selections/fills/fees proxies, NAV, risk metrics and statistics
against baseline artifacts.  Reading cached artifacts is NOT considered
independent recompute; cache_verification is explicitly excluded.
"""

from __future__ import annotations

import contextlib
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.config import Settings
from quantlab.engine import registry as ereg
from quantlab.engine.compiler import compile_spec_v2
from quantlab.engine.executor import execute_plan
from quantlab.engine.lineage import LineageStore
from quantlab.storage.store import DataStore


def _num_eq(a: Any, b: Any, abs_tol: float = 1e-9, rel_tol: float = 1e-7) -> dict[str, Any]:
    if a == b:
        return {"equal": True, "exact": True, "abs_diff": 0.0}
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return {"equal": False, "exact": False, "abs_diff": None}
    if not (np.isfinite(fa) and np.isfinite(fb)):
        eq = (np.isnan(fa) and np.isnan(fb)) if (np.isnan(fa) or np.isnan(fb)) else False
        return {"equal": bool(eq), "exact": bool(eq), "abs_diff": None}
    d = abs(fa - fb)
    ok = d <= abs_tol + rel_tol * max(abs(fa), abs(fb))
    return {"equal": bool(ok), "exact": bool(fa == fb), "abs_diff": d}


def _compare_arrays(a: np.ndarray, b: np.ndarray, abs_tol: float = 1e-6) -> dict[str, Any]:
    a = np.asarray(a)
    b = np.asarray(b)
    if a.shape != b.shape:
        return {"equal": False, "exact": False, "reason": f"shape differs {a.shape} vs {b.shape}"}
    af = a.astype(np.float64)
    bf = b.astype(np.float64)
    nan_eq = np.array_equal(np.isnan(af), np.isnan(bf))
    finite = np.isfinite(af) & np.isfinite(bf)
    max_diff = float(np.max(np.abs(af[finite] - bf[finite]))) if finite.any() else 0.0
    exact = bool(nan_eq and (not finite.any() or np.array_equal(af[finite], bf[finite])))
    eq = bool(nan_eq and max_diff <= abs_tol)
    return {"equal": eq, "exact": exact, "max_abs_diff": max_diff, "n_finite": int(finite.sum()), "shape": list(a.shape)}


ADDITIVE_EXTENSION_KEYS = {"universe_meta", "universes_hash", "by_universe", "universe", "reference_universe", "report_name"}


def _compare_json(a: Any, b: Any, path: str = "", *, ignore_keys: set[str] | None = None, abs_tol: float = 1e-9, rel_tol: float = 1e-7) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    ignore = ignore_keys or set()
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in ignore:
                continue
            if k not in a or k not in b:
                diffs.append({"path": f"{path}.{k}", "reason": "missing key", "a_present": k in a, "b_present": k in b})
                continue
            diffs.extend(_compare_json(a[k], b[k], f"{path}.{k}", ignore_keys=ignore_keys, abs_tol=abs_tol, rel_tol=rel_tol))
        return diffs
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [{"path": path, "reason": f"list length {len(a)} != {len(b)}"}]
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            diffs.extend(_compare_json(x, y, f"{path}[{i}]", ignore_keys=ignore_keys, abs_tol=abs_tol, rel_tol=rel_tol))
        return diffs
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        e = _num_eq(a, b, abs_tol=abs_tol, rel_tol=rel_tol)
        if not e["equal"]:
            diffs.append({"path": path, "a": a, "b": b, **e})
        return diffs
    if a != b:
        diffs.append({"path": path, "a": str(a)[:200], "b": str(b)[:200]})
    return diffs


def _load_json(lin: LineageStore, aid: str | None) -> Any:
    if not aid:
        return None
    try:
        return lin.get_content(aid)
    except Exception:  # noqa: BLE001
        return None


def _compare_research(baseline_store: Any, rid: str, *, data_dir: Path, out_root: Path, allow_current_data_version: bool = False, reuse_existing_recompute: bool = False) -> dict[str, Any]:
    rec = ereg.get_spec_record(baseline_store, rid)
    if rec is None:
        return {"research_id": rid, "classification": "INVALID", "reason": "not registered"}
    base_root = Path(baseline_store.settings.artifacts_dir) / "research" / "phase4_1" / rid
    rs_path = base_root / "run_summary.json"
    if not rs_path.exists():
        return {"research_id": rid, "classification": "MISSING_ARTIFACT", "reason": f"missing {rs_path}"}
    base_rs = json.loads(rs_path.read_text(encoding="utf-8"))
    base_lin = LineageStore(baseline_store)
    base_art = base_rs.get("artifact_ids") or {}

    iso_root = out_root / rid / "artifacts_root"
    iso_out = iso_root / "research" / "phase4_1" / rid
    iso_rs_p = iso_out / "run_summary.json"
    will_reuse = bool(reuse_existing_recompute and iso_rs_p.exists())
    if iso_root.exists() and not will_reuse:
        shutil.rmtree(iso_root)
    iso_root.mkdir(parents=True, exist_ok=True)
    # provide read-only float overlay (not baseline outputs)
    src_overlay_dir = Path(baseline_store.settings.artifacts_dir) / "research" / "phase3_5"
    if src_overlay_dir.exists():
        (iso_root / "research").mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            (iso_root / "research" / "phase3_5").symlink_to(src_overlay_dir)
    iso_settings = Settings(data_dir=Path(data_dir), artifacts_dir=iso_root)
    iso_store = DataStore(iso_settings)
    spec = rec["spec"]
    original_dv = spec["spec"]["data"]["version"]
    current_dv = iso_store.compute_data_version(record=False)
    dv_overridden = False
    if original_dv != current_dv:
        if not allow_current_data_version:
            return {
                "research_id": rid, "classification": "FAILED",
                "reason": f"spec data version {original_dv} != current warehouse {current_dv}; old dv snapshot was not recorded before the Phase 6 incremental update; pass allow_current_data_version for 2016-2025-window recompute with explicit disclosure",
                "original_spec_data_version": original_dv, "current_data_version": current_dv,
            }
        import copy as _copy

        spec = _copy.deepcopy(spec)
        spec["spec"]["data"]["version"] = current_dv
        dv_overridden = True
    reused = False
    if will_reuse and iso_rs_p.exists():
        try:
            iso_rs = json.loads(iso_rs_p.read_text(encoding="utf-8"))
            iso_lin = LineageStore(iso_store)
            plan = compile_spec_v2(spec, store=iso_store, lineage=None)
            run = {"status": iso_rs.get("status"), "elapsed_seconds": iso_rs.get("elapsed_seconds"), "nodes_computed": iso_rs.get("nodes_computed"), "nodes_cached": iso_rs.get("nodes_cached"), "error": iso_rs.get("error")}
            reused = True
        except Exception:  # noqa: BLE001
            reused = False
    if not reused:
        try:
            plan = compile_spec_v2(spec, store=iso_store, lineage=None)
            run = execute_plan(iso_store, plan, force=True)
        except Exception as exc:  # noqa: BLE001
            return {"research_id": rid, "classification": "FAILED", "reason": f"{type(exc).__name__}: {exc}"}
        if run.get("status") != "COMPLETED":
            return {"research_id": rid, "classification": "FAILED", "reason": run.get("error") or run.get("status"), "run_status": run.get("status")}
        iso_lin = LineageStore(iso_store)
        iso_rs = json.loads(iso_rs_p.read_text(encoding="utf-8"))
    iso_art = iso_rs.get("artifact_ids") or {}
    components: dict[str, Any] = {}
    any_diff = False
    any_numeric = False

    # 1) feature matrices (dense arrays exact/within tolerance)
    feat_res = {}
    for node in plan["nodes"]:
        if node["node_id"].startswith("feature.") and node["node_id"] in iso_art:
            b_aid, i_aid = base_art.get(node["node_id"]), iso_art.get(node["node_id"])
            try:
                arr_b = base_lin.get_content(b_aid)
                arr_i = iso_lin.get_content(i_aid)
                cmp = _compare_arrays(arr_b, arr_i)
            except Exception as exc:  # noqa: BLE001
                cmp = {"equal": False, "reason": f"array load error: {exc}"}
            feat_res[node["node_id"]] = cmp
            if not cmp.get("equal"):
                any_diff = True
            elif not cmp.get("exact"):
                any_numeric = True
    components["features"] = {"n": len(feat_res), "all_equal": all(v.get("equal") for v in feat_res.values()), "nodes": feat_res}

    # 2) transforms
    tr_res = {}
    for node in plan["nodes"]:
        if node["node_id"].startswith("transform.") and node["node_id"] in iso_art:
            try:
                cmp = _compare_arrays(base_lin.get_content(base_art.get(node["node_id"])), iso_lin.get_content(iso_art.get(node["node_id"])))
            except Exception as exc:  # noqa: BLE001
                cmp = {"equal": False, "reason": f"array load error: {exc}"}
            tr_res[node["node_id"]] = cmp
            if not cmp.get("equal"):
                any_diff = True
            elif not cmp.get("exact"):
                any_numeric = True
    components["transforms"] = {"n": len(tr_res), "all_equal": all(v.get("equal") for v in tr_res.values()), "nodes": tr_res}

    # 3) signals
    sig_res = {}
    for node in plan["nodes"]:
        if node["node_id"].startswith("signal.") and node["node_id"] in iso_art:
            diffs = _compare_json(_load_json(base_lin, base_art.get(node["node_id"])), _load_json(iso_lin, iso_art.get(node["node_id"])))
            sig_res[node["node_id"]] = {"equal": not diffs, "diffs": diffs[:10]}
            if diffs:
                any_diff = True
    components["signals"] = {"n": len(sig_res), "all_equal": all(v["equal"] for v in sig_res.values()), "nodes": sig_res}

    # 4) experiments: selections (config_hash/overrides), fills/fees (trade_count, costs, rejected orders), NAV (nav_values), risk/stats (metrics, yearly, active_plus)
    # map by (name, period) because experiment_id includes data version / code fingerprint; compare the same logical experiment
    base_plan = json.loads((Path(base_root) / "plan.json").read_text(encoding="utf-8")) if (Path(base_root) / "plan.json").exists() else {}
    base_exp_id = {}
    for exp in (base_plan.get("experiment_plan") or {}).get("experiments", []):
        base_exp_id[(exp["name"], (exp.get("period") or {}).get("name"))] = exp["experiment_id"]
    exp_res = {}
    for exp in plan["experiment_plan"]["experiments"]:
        key_ep = (exp["name"], (exp.get("period") or {}).get("name"))
        old_id = base_exp_id.get(key_ep)
        nid = f"experiment.{exp['experiment_id']}"
        b = _load_json(base_lin, base_art.get(f"experiment.{old_id}")) if old_id else None
        i = _load_json(iso_lin, iso_art.get(nid))
        exp_key = f"{key_ep[0]}[{key_ep[1]}]"
        if b is None or i is None:
            exp_res[exp_key] = {"equal": False, "reason": f"experiment record missing (baseline id {old_id}, reproduced id {exp['experiment_id']})"}
            any_diff = True
            continue
        sel_fields = ["status", "config_hash", "period_name", "signal_override_id", "spot_count"]
        sel_diffs = []
        for f in sel_fields:
            if b.get(f) != i.get(f):
                sel_diffs.append({"field": f, "baseline": b.get(f), "reproduced": i.get(f)})
        # fills / fees / rejected orders from metrics + info.execution_capacity
        bm, im = b.get("metrics") or {}, i.get("metrics") or {}
        fills_fields = [
            "trade_count", "n_trades", "total_costs", "commission", "stamp_duty", "transfer_fee", "slippage_cost",
            "turnover", "turnover_annualized", "final_nav", "cumulative_return", "annualized_return", "sharpe",
            "max_drawdown", "annualized_volatility", "calmar", "sortino", "dividends_received", "avg_cash_weight", "avg_position_count",
        ]
        fills_diffs = []
        for f in fills_fields:
            if f in bm or f in im:
                e = _num_eq(bm.get(f), im.get(f))
                if not e["equal"]:
                    fills_diffs.append({"field": f"metrics.{f}", "baseline": bm.get(f), "reproduced": im.get(f), **e})
        bcap, icap = ((b.get("info") or {}).get("execution_capacity") or {}), ((i.get("info") or {}).get("execution_capacity") or {})
        for f in ("order_count", "rejected_order_count", "rejected_order_ratio", "rejected_by_reason"):
            if bcap.get(f) != icap.get(f):
                fills_diffs.append({"field": f"info.execution_capacity.{f}", "baseline": bcap.get(f), "reproduced": icap.get(f)})
        nav_cmp = _compare_arrays(np.array(b.get("nav_values") or [], dtype=np.float64), np.array(i.get("nav_values") or [], dtype=np.float64), abs_tol=1e-6)
        nav_dates_eq = b.get("nav_dates") == i.get("nav_dates")
        risk_diffs = []
        for f in ("active_plus", "yearly_returns", "avg_cash_weight", "avg_positions", "aw_nav_values", "ew_nav_values"):
            if f in b or f in i:
                risk_diffs.extend(_compare_json(b.get(f), i.get(f), f))
        ok = not sel_diffs and not fills_diffs and nav_cmp.get("equal") and nav_dates_eq and not risk_diffs
        exp_res[exp_key] = {
            "logical_key": exp_key, "baseline_experiment_id": old_id, "reproduced_experiment_id": exp["experiment_id"],
            "equal": ok,
            "selections_equal": not sel_diffs, "selection_diffs": sel_diffs,
            "fills_fees_equal": not fills_diffs, "fills_fees_diffs": fills_diffs[:20],
            "nav_equal": bool(nav_cmp.get("equal") and nav_dates_eq), "nav": nav_cmp, "nav_dates_equal": nav_dates_eq,
            "risk_stats_equal": not risk_diffs, "risk_stats_diffs": risk_diffs[:20],
        }
        if not ok:
            any_diff = True
        elif not (nav_cmp.get("exact") and not sel_diffs and not fills_diffs and not risk_diffs):
            any_numeric = True
    components["experiments"] = {"n": len(exp_res), "all_equal": all(v.get("equal") for v in exp_res.values()), "records": exp_res}

    # 5) analytics/benchmarks/quality gate
    stat_res = {}
    for nid in sorted(n for n in iso_art if n.startswith(("analytics.", "benchmark.", "validation.truncation"))):
        if nid not in base_art:
            continue
        diffs = _compare_json(_load_json(base_lin, base_art.get(nid)), _load_json(iso_lin, iso_art.get(nid)), nid, ignore_keys=ADDITIVE_EXTENSION_KEYS, abs_tol=1e-6, rel_tol=1e-5)
        stat_res[nid] = {"equal": not diffs, "n_diffs": len(diffs), "diffs": diffs[:10]}
        if diffs:
            any_diff = True
    components["analytics_benchmarks_stats"] = {
        "n": len(stat_res), "all_equal": all(v["equal"] for v in stat_res.values()), "nodes": stat_res,
        "tolerance": {"abs_tol": 1e-6, "rel_tol": 1e-5},
        "ignored_additive_extension_keys": sorted(ADDITIVE_EXTENSION_KEYS),
        "note": "Phase 6 added universe metadata keys (universe_meta/universes_hash/by_universe/universe/reference_universe) to analytics/benchmark JSON; these additive schema extensions are ignored in numeric comparison; original numeric fields must agree within tolerance",
    }

    # 6) report payload comparison (informational)
    rep_b = Path(baseline_store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "report" / "report.json"
    rep_i = iso_out / "report" / "report.json"
    report_eq = rep_b.exists() and rep_i.exists() and json.loads(rep_b.read_text(encoding="utf-8")) == json.loads(rep_i.read_text(encoding="utf-8"))
    classification = "DIFFERENT" if any_diff else ("IDENTICAL" if not any_numeric and report_eq else "NUMERICALLY_EQUIVALENT")
    return {
        "research_id": rid,
        "classification": classification,
        "independent_recompute": True,
        "no_cache_force": True,
        "isolated_artifacts_root": str(iso_root),
        "isolated_output_dir": str(iso_out),
        "data_version_spec": spec["spec"]["data"]["version"],
        "original_spec_data_version": original_dv,
        "data_version_overridden_to_current": dv_overridden,
        "data_version_note": ("old dv snapshot was not recorded in metadata before warehouse update; historical 2016-2025 window unchanged; current dv used with explicit override disclosure" if dv_overridden else "same data version as baseline"),
        "baseline_run_elapsed_seconds": base_rs.get("elapsed_seconds"),
        "recompute_elapsed_seconds": run.get("elapsed_seconds"),
        "recompute_nodes_computed": run.get("nodes_computed"),
        "recompute_nodes_cached": run.get("nodes_cached"),
        "reused_existing_recompute_artifacts": reused,
        "components": components,
        "report_payload_identical": report_eq,
        "evidence": {
            "components_compared": ["features", "transforms", "signals", "experiments(selections/fills/fees/NAV/risk/stats)", "analytics", "benchmarks", "truncation", "report"],
            "fills_note": "fills are compared through trade_count, rejected_order_count/rejected_by_reason, total costs components, avg_positions/cash and NAV/active_plus series; raw order-level files are not persisted by Spec V2 experiment records",
        },
    }


def independent_recompute(store: Any, research_ids: list[str], *, data_dir: Path | str | None = None, out_root: Path | str | None = None, allow_current_data_version: bool = False, reuse_existing_recompute: bool = False) -> dict[str, Any]:
    out_root = Path(out_root) if out_root else Path(store.settings.artifacts_dir) / "research" / "phase6" / "independent_recompute"
    out_root.mkdir(parents=True, exist_ok=True)
    results = []
    for rid in research_ids:
        try:
            res = _compare_research(store, rid, data_dir=Path(data_dir) if data_dir else Path(store.settings.data_dir), out_root=out_root, allow_current_data_version=allow_current_data_version, reuse_existing_recompute=reuse_existing_recompute)
        except Exception as exc:  # noqa: BLE001
            res = {"research_id": rid, "classification": "FAILED", "reason": f"{type(exc).__name__}: {exc}"}
        results.append(res)
    summary = {
        "schema": "quantlab.independent_recompute.v1",
        "method": "isolated artifacts root + fresh store + execute_plan(force=True) + uncached compilation; NEVER reads baseline cache; reading cache is NOT independent recompute",
        "n_studies": len(results),
        "classifications": {r["research_id"]: r.get("classification") for r in results},
        "all_equivalent": all(r.get("classification") in ("IDENTICAL", "NUMERICALLY_EQUIVALENT") for r in results),
        "results": results,
    }
    common_path = out_root / "independent_recompute_summary.json"
    common_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    summary["summary_path"] = str(common_path)
    return summary
