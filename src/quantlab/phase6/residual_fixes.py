"""Phase 7.16 residual Phase 6 fixes: primary signal, plan hash diff, direction checks, budget stats, delisting haircut."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any


def diff_nested(a: Any, b: Any, path: str = "") -> list[dict[str, Any]]:
    """Field-level deep diff between two JSON-like payloads."""
    out: list[dict[str, Any]] = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            p = f"{path}/{k}"
            if k not in a:
                out.append({"path": p, "registered": "<missing>", "executed": _short(b[k])})
            elif k not in b:
                out.append({"path": p, "registered": _short(a[k]), "executed": "<missing>"})
            elif a[k] != b[k]:
                if isinstance(a[k], (dict, list)) and isinstance(b[k], (dict, list)):
                    out.extend(diff_nested(a[k], b[k], p))
                else:
                    out.append({"path": p, "registered": _short(a[k]), "executed": _short(b[k])})
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append({"path": f"{path}/length", "registered": len(a), "executed": len(b)})
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            if x != y:
                if isinstance(x, (dict, list)) and isinstance(y, (dict, list)):
                    out.extend(diff_nested(x, y, f"{path}/{i}"))
                else:
                    out.append({"path": f"{path}/{i}", "registered": _short(x), "executed": _short(y)})
    else:
        out.append({"path": path, "registered": _short(a), "executed": _short(b)})
    return out


def _short(v: Any, n: int = 160) -> Any:
    if isinstance(v, (dict, list)):
        s = json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
        return s[:n] + ("…" if len(s) > n else "")
    return v


PLAN_HASH_RELEVANT_FIELDS = (
    "api_version", "plan_version", "research_id", "spec_hash", "data_version",
    "order", "nodes", "experiment_plan", "parameter_bindings",
)


def classify_plan_diff(diffs: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify plan hash differences into data/config/default/metadata/compiler/logic buckets."""
    buckets: dict[str, list[dict[str, Any]]] = {
        "data_version": [], "config_or_default": [], "compiler_or_derived_hash": [],
        "non_computational_metadata": [], "actual_logic": [], "other": [],
    }
    for d in diffs:
        p = str(d["path"])
        if "data_version" in p:
            buckets["data_version"].append(d)
        elif any(tok in p for tok in ("component_fingerprints", "cache_key", "inputs/", "outputs_", "fingerprint", "node_index", "capability_resolution")):
            buckets["compiler_or_derived_hash"].append(d)
        elif any(tok in p for tok in ("/spec/", "parameter_bindings", "experiment_plan", "universe", "factors", "cost", "periods", "experiments")):
            buckets["config_or_default"].append(d)
        elif any(tok in p for tok in ("node_semantics", "nodes", "order", "operator", "expression", "logic")):
            buckets["actual_logic"].append(d)
        elif any(tok in p for tok in ("created_at", "updated_at", "name", "description", "metadata")):
            buckets["non_computational_metadata"].append(d)
        else:
            buckets["other"].append(d)
    return {k: len(v) for k, v in buckets.items()} | {"examples": {k: v[:10] for k, v in buckets.items() if v}}


def audit_illiquidity_plan_hash(
    artifacts_dir: Path,
    engine_db_path: Path,
    *,
    research_id: str = "phase6_auto_illiquidity_regime",
    store: Any | None = None,
) -> dict[str, Any]:
    """Audit registered vs executed plan hash for the illiquidity-regime study.

    Produces a field-level diff where both plans are available and classifies the
    cause.  Under the preregistered protocol an unexplained mismatch blocks
    formal conclusions; the study remains EXPLORATORY and blocked if the
    registered plan payload is not persisted to reproduce the diff.
    """
    import sqlite3

    research_root = artifacts_dir / "research" / "phase4_1" / research_id
    plan_path = research_root / "plan.json"
    executed_plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.exists() else None
    executed_hash = executed_plan.get("plan_hash") if executed_plan else None
    registered_hash = None
    registered_spec = None
    registered_spec_hash = None
    if Path(engine_db_path).exists():
        con = sqlite3.connect(f"file:{engine_db_path}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT spec_json, spec_hash, plan_hash, data_version FROM research_versions WHERE research_id=? ORDER BY version DESC LIMIT 1",
                (research_id,),
            ).fetchone()
            if row:
                registered_spec = json.loads(row[0])
                registered_spec_hash = row[1]
                registered_hash = row[2]
                registered_data_version = row[3]
            else:
                registered_data_version = None
        finally:
            con.close()
    else:
        registered_data_version = None
    executed_spec_hash = executed_plan.get("spec_hash") if executed_plan else None
    executed_data_version = executed_plan.get("data_version") if executed_plan else None
    spec_equal = bool(registered_spec is not None and executed_plan is not None and registered_spec == executed_plan.get("spec"))
    # recompute current compiler plan for a field-level diff against the executed plan
    recompiled = None
    recompute_error = None
    if store is not None:
        try:
            from quantlab.engine.compiler import compile_spec_v2

            if registered_spec is not None:
                recompiled = compile_spec_v2(registered_spec, store=store, allow_data_mismatch=True)
        except Exception as exc:  # noqa: BLE001
            recompute_error = f"{type(exc).__name__}: {exc}"
    recompiled_diff = diff_nested(executed_plan, recompiled) if (executed_plan and recompiled) else []
    recompiled_classification = classify_plan_diff(recompiled_diff) if recompiled_diff else {}
    # Only hash-relevant subset of the recompute diff
    hash_relevant_recompiled = [d for d in recompiled_diff if any(seg in d["path"] for seg in ("/nodes", "/parameter_bindings", "/experiment_plan", "/order", "/spec_hash", "/data_version", "/plan_version", "/api_version"))]
    hashes_match = bool(registered_hash and executed_hash and registered_hash == executed_hash)
    spec_match = bool(registered_spec_hash and executed_spec_hash and registered_spec_hash == executed_spec_hash)
    dv_match = bool(registered_data_version and executed_data_version and registered_data_version == executed_data_version)
    all_recompiled_derived = bool(hash_relevant_recompiled) and all(
        any(tok in d["path"] for tok in ("inputs/", "cache_key", "fingerprint", "outputs_")) for d in hash_relevant_recompiled
    )
    unexplained = not hashes_match
    report = {
        "schema": "quantlab.phase6_plan_hash_audit.v1",
        "research_id": research_id,
        "generated_at": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
        "registered_plan_hash": registered_hash,
        "executed_plan_hash": executed_hash,
        "hashes_match": hashes_match,
        "registered_spec_hash": registered_spec_hash,
        "executed_spec_hash": executed_spec_hash,
        "spec_hash_match": spec_match,
        "registered_data_version": registered_data_version,
        "executed_data_version": executed_data_version,
        "data_version_match": dv_match,
        "registered_spec_json_equals_executed_plan_spec": spec_equal,
        "registered_plan_json_available": False,
        "registered_plan_json_note": "engine.sqlite stores only the registered plan_hash/spec_json; the registered plan payload JSON was not persisted, so a direct registered-vs-executed field diff cannot be produced",
        "executed_vs_current_recompiled": {
            "current_plan_hash": recompiled.get("plan_hash") if recompiled else None,
            "recompute_error": recompute_error,
            "n_diff_fields": len(recompiled_diff),
            "n_hash_relevant_diff_fields": len(hash_relevant_recompiled),
            "classification": recompiled_classification,
            "field_level_diff": recompiled_diff[:300],
            "hash_relevant_diff": hash_relevant_recompiled[:100],
        },
        "classification": {
            "data_version_changed": not dv_match,
            "config_or_default_changed": not spec_equal,
            "spec_or_logic_changed_in_spec": not spec_equal,
            "compiler_or_derived_hash_changed": all_recompiled_derived,
            "non_computational_metadata_only": bool(hashes_match and not spec_equal),
            "unexplained_mismatch": unexplained,
        },
        "classification_summary": (
            "registered and executed plan hashes match."
            if hashes_match
            else (
                ("registered and executed plans share identical spec_hash and data_version; " if (spec_match and dv_match) else
                 f"spec_hash_match={spec_match}, data_version_match={dv_match}; ")
                + "the executed plan's spec_json matches the registered spec. "
                + (f"Recompiling the same spec with the current compiler produces a differing plan hash with {len(hash_relevant_recompiled)} hash-relevant diff fields "
                   f"(derived-bucket counts={recompiled_classification.get('compiler_or_derived_hash', 0)}). " if recompiled else "")
                + f"The registered plan payload JSON was not persisted, so a byte-level field diff between registered ({registered_hash}) and executed ({executed_hash}) cannot be produced; "
                + ("the mismatch is most consistent with a compiler-version/derived-hash change but is not fully provable from artifacts, so it is classified unexplained."
                   if all_recompiled_derived else "the mismatch is classified unexplained.")
            )
        ),
        "formal_conclusion_blocked": bool(unexplained),
        "formal_conclusion_statement": (
            "Plan hashes match; formal provenance traceability check passes."
            if not unexplained
            else "Under the preregistered protocol, an unexplained plan-hash mismatch blocks formal conclusions for this study. Results remain EXPLORATORY only until the registered plan payload is archived and the diff is resolved."
        ),
        "recommended_action": (
            "No action required." if not unexplained
            else "Archive the exact compiled plan JSON at registration time (and compiler version/hash) and re-register a new protocol version before any formal claim; do not retroactively rewrite the executed artifact."
        ),
    }
    out_dir = artifacts_dir / "research" / "phase6" / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"plan_hash_{research_id}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    report["report_path"] = str(out_path)
    return report


def fix_budget_used_configs(store: Any, scope: str, scope_id: str, *, configs_count: int | None = None, research_ids: list[str] | None = None) -> dict[str, Any]:
    """Reconcile budget used_configs with actual config/experiment artifact count (audited)."""
    from quantlab.phase6 import common

    if configs_count is None:
        if not research_ids:
            raise ValueError("configs_count or research_ids required to determine used_configs")
        total = 0
        for rid in research_ids:
            p = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "experiments.json"
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    total += len(data.get("experiments") or [])
                except Exception:  # noqa: BLE001
                    continue
        configs_count = total
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM budgets WHERE scope=? AND scope_id=?", (scope, scope_id)).fetchone()
        if ex is None:
            raise KeyError(f"budget not found: {scope}:{scope_id}")
        before = int(ex["used_configs"])
        con.execute("UPDATE budgets SET used_configs=?, updated_at=? WHERE scope=? AND scope_id=?", (int(configs_count), common.now(), scope, scope_id))
        con.execute(
            "CREATE TABLE IF NOT EXISTS budget_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, scope TEXT, scope_id TEXT, field TEXT, before_value INTEGER, after_value INTEGER, note TEXT)"
        )
        con.execute(
            "INSERT INTO budget_audit (ts, scope, scope_id, field, before_value, after_value, note) VALUES (?,?,?,?,?,?,?)",
            (common.now(), scope, scope_id, "used_configs", before, int(configs_count), "reconciled from artifacts/hypothesis config count"),
        )
    return {"scope": scope, "scope_id": scope_id, "used_configs_before": before, "used_configs_after": int(configs_count), "changed": before != int(configs_count), "used_experiments": int(ex["used_experiments"]), "max_configs": ex["max_configs"]}


def budget_stats(store: Any) -> dict[str, Any]:
    from quantlab.phase6 import ledger

    rows = ledger.budget_status(store)
    issues = []
    for r in rows:
        if r.get("used_configs") is not None and r.get("max_configs") is not None and r["used_configs"] > r["max_configs"]:
            issues.append(f"{r['scope']}:{r['scope_id']} used_configs {r['used_configs']} > max_configs {r['max_configs']}")
        if not isinstance(r.get("used_configs"), int) or r["used_configs"] < 0:
            issues.append(f"{r['scope']}:{r['scope_id']} invalid used_configs {r.get('used_configs')}")
    return {"budgets": rows, "issues": issues, "ok": not issues}


def delisting_haircut_scenarios(total_gross: float, final_nav: float | None, initial_capital: float, base_realized: float | None, haircuts: tuple[float, ...] = (0.0, 0.5, 0.8, 1.0)) -> dict[str, Any]:
    """Separate static PnL sensitivity from full cash-constrained rerun.

    An unlevered cash account cannot have negative NAV under normal rules; a
    linear haircut subtraction may exceed final NAV, which is a static
    sensitivity artifact, not an achievable account state.
    """
    scenarios = {}
    for h in haircuts:
        delta = -total_gross * h
        static_linear = (final_nav + delta) if final_nav is not None else None
        scenarios[f"haircut_{int(round(h * 100))}pct"] = {
            "haircut": h,
            "settlement_proceeds_cny": total_gross * (1.0 - h),
            "static_pnl_sensitivity_cny": delta,
            "return_impact_on_initial_capital": delta / initial_capital if initial_capital else None,
            "estimated_realized_pnl_cny": (base_realized + delta) if base_realized is not None else None,
            "static_final_nav_linear_cny": static_linear,
            "negative_nav_in_static_linear_sensitivity": bool(static_linear is not None and static_linear < 0),
            "cash_constrained_floor_zero_nav_cny": max(0.0, static_linear) if static_linear is not None else None,
            "static_linear_is_achievable_account_nav": False,
            "requires_full_cash_constrained_rerun": True,
            "method": "static_pnl_sensitivity_only",
            "note": "Post-hoc static PnL sensitivity (no reinvestment/cash constraint). Negative linear values are NOT achievable unlevered account NAV; full cash-constrained rerun required for account NAV.",
        }
    return {
        "scenarios": scenarios,
        "methodology_split": {
            "static_pnl_sensitivity": "linear subtraction of haircut loss from final NAV (descriptive only; can go negative and is not an account path)",
            "full_cash_constrained_rerun": "re-run the backtest engine with the haircut policy active and enforced cash>=0 / long-only / board-lot constraints to obtain achievable NAV",
        },
        "unlevered_floor": 0.0,
    }


def run_cash_constrained_haircut_rerun(store: Any, base_config: dict[str, Any], *, haircut: float, run_id: str | None = None) -> dict[str, Any]:
    """Full cash-constrained engine rerun with a delisting haircut (no static subtraction)."""
    from quantlab.portfolio.config import PortfolioConfig
    from quantlab.portfolio.runner import run_portfolio_from_store

    cfg_d = dict(base_config)
    cfg_d["delisted_policy"] = "haircut" if haircut > 0 else "settle_last_close"
    cfg_d["delisted_haircut"] = float(haircut)
    cfg = PortfolioConfig.from_dict(cfg_d)
    import polars as pl

    res = run_portfolio_from_store(store, cfg, run_id=run_id, generate_report=False)
    daily = pl.read_parquet(res.daily_path)
    min_cash = float(daily["cash"].min()) if daily.height and "cash" in daily.columns else None
    min_nav = float(daily["nav"].min()) if daily.height and "nav" in daily.columns else None
    return {
        "run_id": res.run_id,
        "haircut": haircut,
        "policy": cfg.delisted_policy,
        "min_cash": min_cash,
        "min_nav": min_nav,
        "cash_non_negative": bool(min_cash is not None and min_cash >= -1e-6),
        "nav_non_negative": bool(min_nav is not None and min_nav >= -1e-6),
        "final_nav": float(daily["nav"].to_list()[-1]) if daily.height else None,
        "method": "full_cash_constrained_rerun",
    }


__all__ = [
    "diff_nested", "classify_plan_diff", "audit_illiquidity_plan_hash", "fix_budget_used_configs",
    "budget_stats", "delisting_haircut_scenarios", "run_cash_constrained_haircut_rerun",
]
