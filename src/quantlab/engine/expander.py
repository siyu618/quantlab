"""Generic experiment matrix expander.

Supports ``baseline``, ``grid``, ``one_factor_at_a_time``, ``paired_comparison``,
``ablation``, ``seed_repetition``, ``parameter_sensitivity`` and
``walk_forward`` experiments.  Expansion is deterministic (stable IDs from
canonical effective overrides + period), deduplicates identical configs, checks
the experiment / total-backtest budget (error by default; with
``resources.budget_policy=prioritize`` keeps priority order and marks the rest
``unrun``), reports planned total / unique / duplicates / cache-reuse estimate
and estimated resources, and never builds an unbounded Cartesian product.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from typing import Any

from quantlab.engine import spec_v2 as sv2
from quantlab.errors import QuantlabError


class ExperimentBudgetError(QuantlabError):
    def __init__(self, message: str, payload: dict[str, Any]):
        super().__init__(message)
        self.code = "E_WORKFLOW_BUDGET_EXCEEDED"
        self.payload = payload


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _set_path(obj: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur: Any = obj
    for p in parts[:-1]:
        if not isinstance(cur, dict) or p not in cur:
            raise ValueError(f"override path {path!r}: unknown segment {p!r}")
        cur = cur[p]
    if not isinstance(cur, dict):
        raise ValueError(f"override path {path!r}: parent is not a mapping")
    if parts[-1] not in cur:
        raise ValueError(f"override path {path!r}: unknown key {parts[-1]!r}")
    cur[parts[-1]] = copy.deepcopy(value)


def _get_path(obj: dict[str, Any], path: str) -> Any:
    cur: Any = obj
    for p in path.split("."):
        if not isinstance(cur, dict) or p not in cur:
            raise ValueError(f"unknown parameter path {path!r}")
        cur = cur[p]
    return cur


def _merge_nested(dst: dict[str, Any], src: dict[str, Any]) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge_nested(dst[k], v)
        else:
            dst[k] = copy.deepcopy(v)


def apply_overrides(spec: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Apply validated overrides to a normalized spec; returns a new spec."""
    out = copy.deepcopy(spec)
    if not overrides:
        return out
    ov: dict[str, Any] = {}
    for raw_key, val in copy.deepcopy(overrides).items():
        key = raw_key[len("spec."):] if raw_key.startswith("spec.") else raw_key
        if "." in key:
            nested: dict[str, Any] = {}
            cur = nested
            parts = key.split(".")
            for p in parts[:-1]:
                cur[p] = {}
                cur = cur[p]
            cur[parts[-1]] = val
            _merge_nested(ov, nested)
        else:
            if key in ov and isinstance(ov[key], dict) and isinstance(val, dict):
                _merge_nested(ov[key], val)
            else:
                ov[key] = val
    errors: list[str] = []
    sp = out["spec"]
    overridden_keys = set(ov.keys())
    old_transforms = copy.deepcopy(spec["spec"].get("transformations") or [])
    old_transform_by_output = {t.get("output"): t for t in old_transforms if isinstance(t, dict)}
    allowed_groups = ("data", "universe", "portfolio", "execution", "costs", "resources", "validation", "attribution", "reporting")
    for key in list(ov):
        if key not in allowed_groups + ("features", "transformations", "signals", "benchmarks", "statistics", "quality_gates", "experiments"):
            raise sv2.ResearchSpecV2Error(f"unsupported override path {key!r}", errors=[f"unsupported override path {key!r}"])
    for group in allowed_groups:
        if group in ov:
            val = ov.pop(group)
            if not isinstance(val, dict):
                raise sv2.ResearchSpecV2Error(f"override {group!r} must be a mapping", errors=[f"override {group!r} must be a mapping"])
            merged = _deep_merge(sp.get(group, {}), val)
            # remove None keys for optional fields
            merged = {k: v for k, v in merged.items() if v is not None}
            if group == "data":
                sp["data"] = sv2._norm_data(merged, errors)
            elif group == "universe":
                sp["universe"] = sv2._norm_universe(merged, sp["data"], errors)
            elif group == "portfolio":
                sp["portfolio"] = sv2._norm_portfolio(merged, errors)
            elif group == "execution":
                sp["execution"] = sv2._norm_execution(merged, errors)
            elif group == "costs":
                sp["costs"] = sv2._norm_costs(merged, errors)
            elif group == "resources":
                sp["resources"] = sv2._norm_resources(merged, errors)
            elif group == "validation":
                sp["validation"] = sv2._norm_validation(merged, errors)
            elif group == "attribution":
                sp["attribution"] = sv2._norm_attribution(merged, errors)
            elif group == "reporting":
                sp["reporting"] = sv2._norm_reporting(merged, errors)
    if "benchmarks" in ov:
        sp["benchmarks"] = sv2._norm_benchmarks(ov.pop("benchmarks"), errors)
    if "statistics" in ov:
        sp["statistics"] = sv2._norm_statistics(ov.pop("statistics"), errors)
    if "quality_gates" in ov:
        sp["quality_gates"] = sv2._norm_gates(ov.pop("quality_gates"), errors)
    if "features" in ov:
        feats = ov.pop("features")
        if not isinstance(feats, dict):
            raise sv2.ResearchSpecV2Error("features override must be a mapping", errors=["features override must be a mapping"])
        raw_features: dict[str, Any] = {}
        for name, meta in sp["features"].items():
            if meta.get("source") == "external_frozen_factor" and isinstance(meta.get("external_factor"), dict):
                raw_features[name] = {"external_factor": copy.deepcopy(meta["external_factor"]), "description": meta.get("description")}
            else:
                raw_features[name] = meta["expression"]
        for name, val in feats.items():
            if val is None:
                raw_features.pop(name, None)
            elif isinstance(val, dict) and "expr" in val:
                raw_features[name] = val
            else:
                raw_features[name] = val
        sp["features"] = sv2._norm_features(raw_features, errors)
    if "transformations" in ov:
        sp["transformations"] = sv2._norm_transformations(ov.pop("transformations"), sp["features"], errors)
    if "signals" in ov:
        sigs = ov.pop("signals")
        if not isinstance(sigs, dict):
            raise sv2.ResearchSpecV2Error("signals override must be a mapping", errors=["signals override must be a mapping"])
        cur = {k: {"feature": v["feature"], "direction": v["direction"]} for k, v in sp["signals"].items() if not v.get("alias_of")}
        for name, val in sigs.items():
            if val is None:
                cur.pop(name, None)
            elif isinstance(val, dict):
                merged_sig = dict(cur.get(name, {}))
                merged_sig.update(val)
                cur[name] = merged_sig
            else:
                cur[name] = {"feature": val}
        available = dict(sp["features"])
        for t in sp["transformations"]:
            available[t["output"]] = {"name": t["output"]}
        sp["signals"] = sv2._norm_signals(cur, available, errors)
    elif not errors and ("transformations" in overridden_keys or "features" in overridden_keys):
        # Generic override semantics: if transformations/features are replaced or removed and the
        # caller did not explicitly override signals, remap signals that referenced outputs of
        # removed transformations back to that transformation's input feature (recursively).
        # e.g. neutralization baseline + override {"transformations": []} -> raw signal feature.
        new_available = set(sp["features"]) | {t["output"] for t in sp["transformations"]}
        cur_signals: dict[str, Any] = {}
        for name, v in sp["signals"].items():
            if v.get("alias_of"):
                continue
            item: dict[str, Any] = {"feature": v["feature"], "direction": v.get("direction", "ascending")}
            if v.get("description") is not None:
                item["description"] = v.get("description")
            cur_signals[name] = item
        remap_errors: list[str] = []
        for name, item in cur_signals.items():
            feat = item["feature"]
            cur = feat
            seen: set[str] = set()
            while cur not in new_available and cur in old_transform_by_output and cur not in seen:
                seen.add(cur)
                cur = old_transform_by_output[cur].get("input")
            if cur not in new_available:
                remap_errors.append(
                    f"signal {name!r}: feature {feat!r} is not defined after override and is not a removed transformation output"
                )
            else:
                item["feature"] = cur
        if remap_errors:
            raise sv2.ResearchSpecV2Error("; ".join(remap_errors), errors=remap_errors)
        sp["signals"] = sv2._norm_signals(cur_signals, new_available, errors)
    if "experiments" in ov:
        merged_exp = _deep_merge(sp.get("experiments", {}), ov.pop("experiments"))
        sp["experiments"] = sv2._norm_experiments(merged_exp, sp["features"], sp["portfolio"], sp["data"], sp["resources"], errors)
    if ov:
        raise sv2.ResearchSpecV2Error(f"unsupported override path(s) {sorted(ov)}", errors=[f"unsupported override path(s) {sorted(ov)}"])
    if errors:
        raise sv2.ResearchSpecV2Error("; ".join(errors), errors=errors)
    return out


def _effective_experiment_spec(base_spec: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    return apply_overrides(base_spec, overrides)


def _resolved_summary(eff_spec: dict[str, Any]) -> dict[str, Any]:
    sp = eff_spec["spec"]
    return {
        "data": {k: sp["data"][k] for k in ("version", "start", "end", "warmup_days", "label_horizon")},
        "universe": sp["universe"],
        "portfolio": sp["portfolio"],
        "execution": sp["execution"],
        "costs": sp["costs"],
        "signals": {k: {"feature": v["feature"], "direction": v["direction"]} for k, v in sp["signals"].items()},
        "random_seed": sp["resources"]["random_seed"],
        "benchmark_names": [b["name"] for b in sp["benchmarks"]],
    }


def _experiment_id(eff_spec: dict[str, Any], period: dict[str, Any]) -> str:
    payload = {
        "spec_hash": sv2.spec_hash(eff_spec),
        "period": period,
    }
    return "exp_" + hashlib.sha256(_canon(payload).encode("utf-8")).hexdigest()[:12]


def _make_override_variations(base_spec: dict[str, Any], variations: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    """Return raw variant descriptors {name, overrides, source}."""
    base = dict(base_spec.get("experiments", {}).get("baseline") or {})
    out: list[dict[str, Any]] = []
    for v in variations:
        if "overrides" in v:
            ov = _deep_merge(base, v["overrides"]) if v.get("base") is None else copy.deepcopy(v["overrides"])
            out.append({"name": str(v["name"]), "overrides": ov, "source": source})
        elif "path" in v or "parameter" in v:
            path = v.get("path") or v.get("parameter")
            for val in v.get("values") or []:
                ov = copy.deepcopy(base)
                parts = path.split(".")
                cur = ov
                for p in parts[:-1]:
                    if p not in cur or not isinstance(cur[p], dict):
                        cur[p] = {}
                    cur = cur[p]
                cur[parts[-1]] = val
                out.append({
                    "name": str(v.get("name") or sv2._slug_from_path(path)) + "_" + _slug_val(val),
                    "overrides": ov, "source": source, "parameter": path, "value": val,
                })
        elif "seeds" in v:
            for s in v["seeds"]:
                ov = copy.deepcopy(base)
                ov.setdefault("resources", {})["random_seed"] = int(s)
                out.append({"name": f"{v.get('name', 'seed')}_{s}", "overrides": ov, "source": "seed", "parameter": "resources.random_seed", "value": int(s)})
    return out


def _slug_val(v: Any) -> str:
    s = str(v).lower().replace("-", "m").replace(" ", "_")
    s = "".join(c if c.isalnum() or c == "_" else "_" for c in s)
    return s[:40] or "v"


def walk_forward_splits(
    start: str, end: str, *, train_years: int = 3, validation_months: int = 6,
    test_months: int = 6, step_months: int = 6, embargo_days: int = 5,
    purge: bool = True, horizon_days: int = 5,
) -> list[dict[str, Any]]:
    """Generate purged/embargoed rolling walk-forward split date ranges."""
    s = dt.date.fromisoformat(start)
    e = dt.date.fromisoformat(end)

    def add_months(d: dt.date, months: int) -> dt.date:
        y = d.year + (d.month - 1 + months) // 12
        m = (d.month - 1 + months) % 12 + 1
        day = min(d.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
        return dt.date(y, m, day)

    splits: list[dict[str, Any]] = []
    cursor = dt.date(s.year + train_years, s.month, min(s.day, 28))
    anchor_start = dt.date(s.year, s.month, s.day)
    max_splits = 200
    while cursor < e and len(splits) < max_splits:
        train_start = anchor_start
        train_end = cursor - dt.timedelta(days=embargo_days + (horizon_days if purge else 0))
        val_end = add_months(cursor, validation_months) if validation_months > 0 else cursor
        test_end = add_months(val_end, test_months) - dt.timedelta(days=1)
        if test_end > e:
            test_end = e
        if cursor >= e or test_end <= cursor:
            break
        splits.append({
            "split_id": len(splits),
            "train_start": train_start.isoformat(),
            "train_end": train_end.isoformat(),
            "validation_start": cursor.isoformat(),
            "validation_end": (val_end - dt.timedelta(days=1)).isoformat(),
            "test_start": cursor.isoformat(),
            "test_end": test_end.isoformat(),
            "embargo_days": int(embargo_days),
            "purged_horizon_days": int(horizon_days) if purge else 0,
        })
        cursor = add_months(cursor, step_months)
        if step_months <= 0:
            break
    return splits


def plan_experiments(
    spec: dict[str, Any],
    *,
    cached_experiment_ids: set[str] | None = None,
    include_robustness: bool = True,
) -> dict[str, Any]:
    """Expand the experiment matrix and return the planned experiments and stats."""
    sp = spec["spec"]
    exp = sp["experiments"]
    etype = exp["type"]
    resources = sp["resources"]
    max_exp = int(exp.get("max_experiments", resources["max_experiments"]))
    max_total = int(exp.get("max_total_backtests") or resources["max_total_backtests"])
    policy = resources.get("budget_policy", "error")
    periods = exp.get("periods") or [{"name": "full", "start": sp["data"]["start"], "end": sp["data"]["end"]}]
    base_overrides = copy.deepcopy(exp.get("baseline") or {})
    raw_variants: list[dict[str, Any]] = []
    variations = exp.get("variations") or []

    if etype == "baseline":
        raw_variants = [{"name": "baseline", "overrides": base_overrides, "source": "baseline"}]
        # explicit variations in baseline type are still expanded as named variants
        if variations:
            raw_variants.extend(_make_override_variations(spec, variations, "variation"))
    elif etype == "grid":
        if not variations:
            raw_variants = [{"name": "baseline", "overrides": base_overrides, "source": "baseline"}]
        else:
            # Cartesian product over parameter variations (bounded hard cap 5000 before budget check)
            axes: list[list[dict[str, Any]]] = []
            for v in variations:
                if "path" in v or "parameter" in v:
                    path = v.get("path") or v.get("parameter")
                    vals = v.get("values") or []
                    axis = []
                    for val in vals:
                        sub = {}
                        cur = sub
                        parts = path.split(".")
                        for p in parts[:-1]:
                            cur[p] = {}
                            cur = cur[p]
                        cur[parts[-1]] = val
                        axis.append({"axis_value": val, "axis_path": path, "override": sub})
                    axes.append(axis)
                elif "overrides" in v:
                    axes.append([{"axis_value": v["name"], "override": v["overrides"]}])
            total = 1
            for a in axes:
                total *= max(len(a), 1)
            if total > 5000:
                raise ExperimentBudgetError(
                    f"grid expansion would produce {total} experiments (>5000 hard cap); narrow the grid",
                    {"planned_raw": total, "hard_cap": 5000},
                )
            import itertools

            for combo in itertools.product(*axes):
                ov = copy.deepcopy(base_overrides)
                names = []
                for item in combo:
                    ov = _deep_merge(ov, item["override"])
                    names.append(_slug_val(item["axis_value"]))
                raw_variants.append({"name": "grid_" + "_".join(names), "overrides": ov, "source": "grid"})
    elif etype in ("one_factor_at_a_time", "parameter_sensitivity"):
        raw_variants = [{"name": "baseline", "overrides": base_overrides, "source": "baseline"}]
        raw_variants.extend(_make_override_variations(spec, variations, etype))
    elif etype in ("paired_comparison", "ablation"):
        raw_variants = [{"name": "baseline", "overrides": base_overrides, "source": "baseline"}]
        for v in variations:
            if "overrides" in v:
                ov = _deep_merge(base_overrides, v["overrides"])
                raw_variants.append({"name": str(v["name"]), "overrides": ov, "source": etype})
            else:
                raw_variants.extend(_make_override_variations(spec, [v], etype))
    elif etype == "seed_repetition":
        seeds_var = next((v for v in variations if "seeds" in v), None)
        seeds = seeds_var["seeds"] if seeds_var else [0, 1, 2]
        raw_variants = []
        for s in seeds:
            ov = copy.deepcopy(base_overrides)
            ov.setdefault("resources", {})["random_seed"] = int(s)
            raw_variants.append({"name": f"seed_{s}", "overrides": ov, "source": "seed_repetition", "parameter": "resources.random_seed", "value": int(s)})
    elif etype == "walk_forward":
        wf = sp["validation"].get("walk_forward") or {}
        splits = walk_forward_splits(
            sp["data"]["start"], sp["data"]["end"],
            train_years=int(wf.get("train_years", 3)),
            validation_months=int(wf.get("validation_months", 6)),
            test_months=int(wf.get("test_months", 6)),
            step_months=int(wf.get("step_months", 6)),
            embargo_days=int(max(wf.get("embargo_days", 5), sp["validation"].get("embargo_days", 0))),
            purge=bool(sp["validation"].get("purge", True)),
            horizon_days=int(sp["data"]["label_horizon"]),
        )
        periods = [{"name": f"wf_{s['split_id']}", "start": s["test_start"], "end": s["test_end"]} for s in splits] or periods
        raw_variants = [{"name": "baseline", "overrides": base_overrides, "source": "baseline"}]
        if variations:
            raw_variants.extend(_make_override_variations(spec, variations, "walk_forward"))
    else:  # pragma: no cover - validated enum
        raise sv2.ResearchSpecV2Error(f"unsupported experiment type {etype!r}", errors=[f"unsupported experiment type {etype!r}"])

    # robustness sweeps are parameter_sensitivity variations appended after primary experiments
    if include_robustness:
        for r in sp.get("robustness") or []:
            raw_variants.extend(_make_override_variations(spec, [r], "robustness"))

    planned_unique: dict[str, dict[str, Any]] = {}
    duplicates: list[dict[str, Any]] = []
    planned_raw = 0
    errors_found: list[dict[str, Any]] = []
    for rv in raw_variants:
        try:
            eff = _effective_experiment_spec(spec, rv["overrides"])
        except sv2.ResearchSpecV2Error as exc:
            errors_found.append({"name": rv["name"], "error": str(exc), "code": exc.code})
            continue
        for per in periods:
            planned_raw += 1
            # data window must cover the period
            if per["start"] < eff["spec"]["data"]["start"] or per["end"] > eff["spec"]["data"]["end"]:
                errors_found.append({"name": rv["name"], "period": per["name"], "error": "period outside data window"})
                continue
            eid = _experiment_id(eff, per)
            entry = {
                "experiment_id": eid,
                "name": rv["name"],
                "source": rv["source"],
                "parameter": rv.get("parameter"),
                "value": rv.get("value"),
                "overrides": rv["overrides"],
                "period": per,
                "spec_hash": sv2.spec_hash(eff),
                "effective_params": _resolved_summary(eff),
                "effective_spec": eff,
            }
            if eid in planned_unique:
                duplicates.append({"experiment_id": eid, "name": rv["name"], "period": per["name"], "duplicate_of": planned_unique[eid]["name"]})
                continue
            planned_unique[eid] = entry
    if errors_found:
        raise sv2.ResearchSpecV2Error(
            "experiment expansion failed: " + "; ".join(f"{e['name']}: {e['error']}" for e in errors_found),
            errors=[f"{e['name']}: {e['error']}" for e in errors_found],
        )
    all_experiments = list(planned_unique.values())
    n_unique = len(all_experiments)
    budget_violation = n_unique > max_exp or planned_raw > max_total
    unrun: list[dict[str, Any]] = []
    if budget_violation:
        if policy == "error":
            raise ExperimentBudgetError(
                f"experiment budget exceeded: unique_experiments={n_unique} (max {max_exp}), total_backtests={planned_raw} (max {max_total})",
                {"n_unique": n_unique, "n_planned_raw": planned_raw, "max_experiments": max_exp, "max_total_backtests": max_total},
            )
        kept: list[dict[str, Any]] = []
        for e in all_experiments:
            if len(kept) < max_exp and len(kept) < max_total:
                kept.append(e)
            else:
                unrun.append({"experiment_id": e["experiment_id"], "name": e["name"], "period": e["period"]["name"], "reason": "budget_exceeded", "source": e["source"]})
        all_experiments = kept
    cached = cached_experiment_ids or set()
    cache_reusable = sum(1 for e in all_experiments if e["experiment_id"] in cached)
    return {
        "type": etype,
        "periods": periods,
        "experiments": all_experiments,
        "unrun": unrun,
        "stats": {
            "n_planned_raw": planned_raw,
            "n_unique": n_unique,
            "n_duplicates": len(duplicates),
            "n_scheduled": len(all_experiments),
            "n_unrun": len(unrun),
            "n_cache_reusable": cache_reusable,
            "n_cache_miss": len(all_experiments) - cache_reusable,
            "budget": {
                "max_experiments": max_exp,
                "max_total_backtests": max_total,
                "budget_policy": policy,
                "exceeded": budget_violation,
                "within_budget": not budget_violation,
            },
            "duplicates": duplicates,
            "estimated_resources": {
                "n_backtests": len(all_experiments),
                "n_features": len(spec["spec"]["features"]) + len(spec["spec"]["transformations"]),
                "estimated_panel_arrays": 8,
                "estimated_memory_mb_per_worker": 1500,
                "threads": resources.get("threads", 1),
                "memory_budget_mb": resources.get("memory_budget_mb", 0),
                "note": "single shared daily panel + cached feature matrices; backtests reuse the same BatchContext",
            },
        },
    }


__all__ = [
    "ExperimentBudgetError",
    "apply_overrides",
    "plan_experiments",
    "walk_forward_splits",
]
