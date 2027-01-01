"""Generic experiment records built on the existing Run Manifest registry.

Each experiment is stored immutably at
``<artifacts>/research/<research_id>/experiments/<experiment_id>.json`` and is
mirrored (best effort) into the existing ``artifacts/run_manifests`` registry
via :func:`quantlab.operations.run_manifest.record_run_manifest`.  Failed
experiments are recorded with ``status="FAILED"`` and are never discarded.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from pathlib import Path
from typing import Any

from quantlab.lab.reproduction_tools import write_workspace_reproduction_record
from quantlab.lab.workspace import (
    REQUIRED_EXPERIMENT_FIELDS,
    _code_version,
    _data_version,
    experiment_dir,
    init_workspace,
    record_workspace_experiment,
    research_workspace_dir,
)
from quantlab.timeutil import now_iso

_ALLOWED_PAYLOAD_KEYS = set(REQUIRED_EXPERIMENT_FIELDS) | {
    "name",
    "research_stage",
    "config_hash",
    "study_id",
    "error",
    "started_at",
    "finished_at",
    "raw_metrics",
    "parameter",
    "period",
    "experiment_name",
    "artifacts_meta",
    "factor_id",
    "factor_version",
    "factor_code_hash",
    "factor_metadata_hash",
    "factor_definition_type",
    "factor_parameters",
    "factor_source_type",
    "factor_research_id",
    "factor_content_hash",
    "factor_values_sha256",
    "factor_run_id",
    "factor_validation_warnings",
    "factor_duplicate_factor_evidence",
    "overrides",
    "effective_transformations",
    "effective_signal_feature",
    "portfolio_config_hash",
    "effective_spec_hash",
}


def _clean_json(obj: Any) -> Any:
    import math

    import numpy as np

    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, np.floating):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_clean_json(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json(v) for v in obj]
    if isinstance(obj, (Path,)):
        return str(obj)
    return obj


def _next_experiment_id(research_id: str, name: str | None) -> str:
    raw = f"{research_id}:{name or ''}:{now_iso()}"
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]
    prefix = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (name or "exp"))[:32]
    return f"{prefix}_{h}"


def create_experiment(
    store: Any,
    research_id: str,
    *,
    experiment_id: str | None = None,
    name: str | None = None,
    question: str | None = None,
    hypothesis: str | None = None,
    status: str = "SUCCEEDED",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create one immutable experiment record (all required fields populated)."""
    raw = dict(payload or {})
    unknown = sorted(set(raw) - _ALLOWED_PAYLOAD_KEYS)
    if unknown:
        raise ValueError(f"unknown experiment field(s): {unknown}; allowed: {sorted(_ALLOWED_PAYLOAD_KEYS)}")
    manifest = init_workspace(store, research_id, question=question, hypothesis=hypothesis)
    eid = str(experiment_id or raw.get("experiment_id") or _next_experiment_id(research_id, name or raw.get("name")))
    dv = raw.get("dataset_version") or manifest.get("data_version") or _data_version(store)
    warnings = list(raw.get("warnings") or [])
    missing: list[str] = []
    record: dict[str, Any] = {
        "schema": "quantlab.research_experiment.v1",
        "research_id": research_id,
        "experiment_id": eid,
        "experiment_name": raw.get("experiment_name") or raw.get("name") or name,
        "parent_experiment_id": raw.get("parent_experiment_id"),
        "question": raw.get("question") or manifest.get("question"),
        "hypothesis": raw.get("hypothesis") or manifest.get("hypothesis"),
        "factor_definition": raw.get("factor_definition"),
        "factor_id": raw.get("factor_id"),
        "factor_version": raw.get("factor_version"),
        "factor_code_hash": raw.get("factor_code_hash"),
        "factor_metadata_hash": raw.get("factor_metadata_hash"),
        "factor_definition_type": raw.get("factor_definition_type"),
        "factor_parameters": _clean_json(raw.get("factor_parameters") or {}),
        "factor_source_type": raw.get("factor_source_type"),
        "factor_research_id": raw.get("factor_research_id"),
        "factor_content_hash": raw.get("factor_content_hash"),
        "factor_values_sha256": raw.get("factor_values_sha256"),
        "factor_run_id": raw.get("factor_run_id"),
        "factor_validation_warnings": list(raw.get("factor_validation_warnings") or []),
        "factor_duplicate_factor_evidence": raw.get("factor_duplicate_factor_evidence"),
        "overrides": raw.get("overrides"),
        "effective_transformations": raw.get("effective_transformations"),
        "effective_signal_feature": raw.get("effective_signal_feature"),
        "portfolio_config_hash": raw.get("portfolio_config_hash"),
        "effective_spec_hash": raw.get("effective_spec_hash"),
        "dataset_version": dv,
        "universe_definition": raw.get("universe_definition"),
        "code_version": raw.get("code_version") or _code_version(),
        "strategy_parameters": raw.get("strategy_parameters") or {},
        "transaction_cost_model": raw.get("transaction_cost_model") or {},
        "benchmark": raw.get("benchmark") or [],
        "random_seed": raw.get("random_seed"),
        "train_period": raw.get("train_period"),
        "validation_period": raw.get("validation_period"),
        "test_period": raw.get("test_period"),
        "execution_time_seconds": raw.get("execution_time_seconds"),
        "status": str(raw.get("status") or status),
        "metrics": _clean_json(raw.get("metrics") or {}),
        "raw_metrics": _clean_json(raw.get("raw_metrics") or {}),
        "warnings": warnings,
        "artifacts": _clean_json(raw.get("artifacts") or []),
        "conclusion": raw.get("conclusion"),
        "error": raw.get("error"),
        "config_hash": raw.get("config_hash"),
        "study_id": raw.get("study_id"),
        "research_stage": raw.get("research_stage") or manifest.get("research_stage") or "EXPLORATORY",
        "parameter": raw.get("parameter"),
        "period": raw.get("period"),
        "created_at": now_iso(),
        "started_at": raw.get("started_at"),
        "finished_at": raw.get("finished_at"),
        "immutable": True,
    }
    for key in REQUIRED_EXPERIMENT_FIELDS:
        if key == "warnings":
            continue  # empty warnings list is valid; not a missing field
        if record.get(key) in (None, "", [], {}):
            missing.append(key)
    if missing:
        warnings.append(f"unspecified fields: {missing}")
        record["warnings"] = warnings
    record["fields_missing"] = missing
    record = _clean_json(record)
    return record_workspace_experiment(store, research_id, record)


def record_failed_experiment(
    store: Any,
    research_id: str,
    *,
    name: str,
    error: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw = dict(payload or {})
    raw["error"] = str(error)
    raw["conclusion"] = raw.get("conclusion") or "FAILED: experiment did not complete; retained for transparency."
    return create_experiment(
        store, research_id, name=name, status="FAILED", payload=raw,
    )


def find_experiment_record(
    store: Any, experiment_id: str, *, research_id: str | None = None
) -> dict[str, Any] | None:
    if research_id:
        try:
            p = experiment_dir(store, research_id, experiment_id)
        except ValueError:
            return None
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None
    root = Path(store.settings.artifacts_dir) / "research"
    if not root.exists():
        return None
    # direct path search first (fast, avoids scanning phase4_1 internals)
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in ("phase4_1", "phase4", "phase3", "phase3_5", "phase5", "phase6", "papers"):
            continue
        p = child / "experiments" / f"{experiment_id}.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def list_experiment_records(
    store: Any, *, research_id: str | None = None, limit: int = 100, status: str | None = None
) -> list[dict[str, Any]]:
    root = Path(store.settings.artifacts_dir) / "research"
    if research_id:
        dirs = [root / research_id / "experiments"]
    else:
        dirs = []
        if root.exists():
            dirs = [
                c / "experiments"
                for c in sorted(root.iterdir())
                if c.is_dir() and c.name not in ("phase4_1", "phase4", "phase3", "phase3_5", "phase5", "phase6", "papers")
            ]
    out: list[dict[str, Any]] = []
    for d in dirs:
        if not d.exists():
            continue
        for p in sorted(d.glob("*.json")):
            with contextlib.suppress(Exception):
                rec = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(rec, dict):
                    continue
                if status and rec.get("status") != status:
                    continue
                out.append(rec)
    out.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("experiment_id"))), reverse=True)
    return out[: max(int(limit), 0)] if limit else out


def _compact(rec: dict[str, Any]) -> dict[str, Any]:
    metrics = rec.get("metrics") or {}
    keep = (
        "cumulative_return", "annualized_return", "annualized_volatility", "sharpe", "sortino",
        "max_drawdown", "calmar", "total_costs", "turnover_annualized", "trade_count", "rank_ic", "hac_t",
    )
    return {
        "research_id": rec.get("research_id"),
        "study_id": rec.get("study_id"),
        "experiment_id": rec.get("experiment_id"),
        "experiment_name": rec.get("experiment_name"),
        "status": rec.get("status"),
        "factor_id": rec.get("factor_id"),
        "factor_version": rec.get("factor_version"),
        "factor_code_hash": rec.get("factor_code_hash"),
        "factor_content_hash": rec.get("factor_content_hash"),
        "factor_research_id": rec.get("factor_research_id"),
        "factor_values_sha256": rec.get("factor_values_sha256"),
        "factor_run_id": rec.get("factor_run_id"),
        "factor_definition_type": rec.get("factor_definition_type"),
        "factor_validation_warnings": rec.get("factor_validation_warnings") or [],
        "factor_duplicate_factor_evidence": rec.get("factor_duplicate_factor_evidence"),
        "config_hash": rec.get("config_hash"),
        "portfolio_config_hash": rec.get("portfolio_config_hash"),
        "effective_spec_hash": rec.get("effective_spec_hash"),
        "overrides": rec.get("overrides"),
        "effective_transformations": rec.get("effective_transformations"),
        "effective_signal_feature": rec.get("effective_signal_feature"),
        "dataset_version": rec.get("dataset_version"),
        "factor_definition": rec.get("factor_definition"),
        "benchmark": rec.get("benchmark"),
        "random_seed": rec.get("random_seed"),
        "test_period": rec.get("test_period"),
        "execution_time_seconds": rec.get("execution_time_seconds"),
        "metrics": {k: metrics.get(k) for k in keep if k in metrics},
        "warnings": rec.get("warnings") or [],
        "conclusion": rec.get("conclusion"),
        "error": rec.get("error"),
        "created_at": rec.get("created_at"),
        "record_path": str(rec.get("_path")) if rec.get("_path") else None,
    }


def show_experiment_record(
    store: Any, experiment_id: str, *, research_id: str | None = None
) -> dict[str, Any]:
    rec = find_experiment_record(store, experiment_id, research_id=research_id)
    if rec is None:
        raise KeyError(f"experiment {experiment_id!r} not found")
    artifacts = []
    for a in rec.get("artifacts") or []:
        p = a.get("path") if isinstance(a, dict) else str(a)
        artifacts.append({"path": p, "exists": bool(p and Path(str(p)).exists())})
    out = dict(rec)
    out["artifact_status"] = artifacts
    try:
        from quantlab.operations.run_manifest import read_run_manifest

        out["run_manifest"] = read_run_manifest(store, experiment_id)
    except Exception:  # noqa: BLE001
        out["run_manifest"] = None
    return out


def _diff_numeric(a: Any, b: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            va, vb = a.get(k), b.get(k)
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool) and not isinstance(vb, bool):
                out[k] = {"a": float(va), "b": float(vb), "delta_b_minus_a": float(vb) - float(va)}
    return out


def compare_experiment_records(store: Any, id_a: str, id_b: str) -> dict[str, Any]:
    a = find_experiment_record(store, id_a)
    b = find_experiment_record(store, id_b)
    if a is None:
        raise KeyError(f"experiment {id_a!r} not found")
    if b is None:
        raise KeyError(f"experiment {id_b!r} not found")
    compare_fields = (
        "factor_definition", "dataset_version", "universe_definition", "strategy_parameters",
        "transaction_cost_model", "benchmark", "random_seed", "train_period", "validation_period",
        "test_period", "research_stage",
    )
    diffs = {
        f: {"a": a.get(f), "b": b.get(f), "same": a.get(f) == b.get(f)}
        for f in compare_fields
    }
    metric_a = a.get("metrics") or {}
    metric_b = b.get("metrics") or {}
    return {
        "a": _compact(a),
        "b": _compact(b),
        "same_data_version": a.get("dataset_version") == b.get("dataset_version"),
        "different_fields": [f for f, d in diffs.items() if not d["same"]],
        "field_diffs": diffs,
        "metric_diffs": _diff_numeric(metric_a, metric_b),
        "conclusion": {"a": a.get("conclusion"), "b": b.get("conclusion")},
        "warnings": {"a": a.get("warnings") or [], "b": b.get("warnings") or []},
    }


def reproduce_experiment_record(
    store: Any,
    experiment_id: str,
    *,
    mode: str = "cache_verification",
    abs_tol: float = 1e-9,
    rel_tol: float = 1e-7,
) -> dict[str, Any]:
    rec = find_experiment_record(store, experiment_id)
    if rec is None:
        raise KeyError(f"experiment {experiment_id!r} not found")
    study_id = rec.get("study_id") or rec.get("research_id")
    research_id = rec.get("research_id") or study_id
    from quantlab.engine import registry as ereg

    try:
        registered = study_id and ereg.get_spec_record(store, str(study_id)) is not None
    except Exception:  # noqa: BLE001
        registered = False
    if registered:
        res = ereg.reproduce_research(store, str(study_id), mode=mode)
        cls = str(res.get("classification") or "FAILED")
        out = {
            "experiment_id": experiment_id,
            "study_id": study_id,
            "research_id": study_id,
            "mode": res.get("mode") or mode,
            "requested_mode": mode,
            "classification": cls,
            "identical": bool(res.get("identical")),
            "verification_level": "engine_reprobation",
            "recomputation_performed": True,
            "study_linked": True,
            "reason": res.get("reason"),
            "diffs": res.get("diffs") or [],
            "numeric_diffs": res.get("numeric_diffs") or [],
            "additive_fields": res.get("additive_fields") or [],
            "elapsed_seconds": res.get("elapsed_seconds"),
            "nodes_computed": res.get("nodes_computed"),
            "nodes_cached": res.get("nodes_cached"),
            "reproduced_dir": res.get("reproduced_dir"),
            "run_status": res.get("run_status") or res.get("status"),
            "tolerance": {"abs": abs_tol, "rel": rel_tol},
            "external_factor_reproduction": res.get("external_factor_reproduction"),
            "study_reproduce": {
                k: res.get(k) for k in ("classification", "identical", "elapsed_seconds", "reason", "external_factor_reproduction")
            },
            "record_metrics": rec.get("metrics") or {},
            "artifacts": rec.get("artifacts") or [],
            "dataset_version": rec.get("dataset_version"),
        }
        wrote = write_workspace_reproduction_record(store, str(study_id), out)
        if wrote is not None:
            out["reproduction_record"] = str(wrote)
        return out
    # No registered study: verify recorded artifacts exist (cache verification only).
    arts = rec.get("artifacts") or []
    missing = []
    for a in arts:
        p = a.get("path") if isinstance(a, dict) else str(a)
        if not p or not Path(str(p)).exists():
            missing.append(str(p))
    if missing or not arts:
        cls = "MISSING_ARTIFACT"
        reason = f"missing artifacts or no recorded artifacts: {missing or 'none recorded'}"
    else:
        cls = "PRESENCE_ONLY"
        reason = (
            "all recorded artifact paths exist, but this is a presence check only "
            "(no engine recomputation); link the experiment to a registered study or supply "
            "genuine recomputation evidence for reproducibility PASS"
        )
    out = {
        "experiment_id": experiment_id,
        "study_id": study_id,
        "research_id": research_id,
        "mode": "presence_only" if not registered else mode,
        "requested_mode": mode,
        "classification": cls,
        "identical": False,
        "verification_level": "presence_only",
        "recomputation_performed": False,
        "study_linked": bool(registered),
        "reason": reason,
        "diffs": missing,
        "tolerance": {"abs": abs_tol, "rel": rel_tol},
        "record_metrics": rec.get("metrics") or {},
        "artifacts": arts,
        "dataset_version": rec.get("dataset_version"),
    }
    # Presence-only checks are never persisted as reproduction evidence and never yield PASS.
    return out


def _auto_conclusion(entry: dict[str, Any], period_name: str) -> str:
    metrics = entry.get("metrics") or {}
    parts = [f"{k}={metrics[k]}" for k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "total_costs") if isinstance(metrics.get(k), (int, float))]
    status = "ok" if entry.get("status") == "ok" else str(entry.get("status") or "FAILED")
    detail = (", ".join(parts) if parts else "no headline metrics recorded")
    return f"auto-ingested engine experiment '{entry.get('name')}' period={period_name} status={status}: {detail}"


def import_study_experiments(store: Any, research_id: str, *, elapsed_seconds: float | None = None) -> dict[str, Any]:
    """Ingest an existing registered V2 study's experiments into lab workspace records.

    Read-only on existing study artifacts; writes only ``artifacts/research/<id>/experiments``.
    """
    from quantlab.engine import registry as ereg

    rec = ereg.get_spec_record(store, research_id)
    if rec is None:
        raise KeyError(f"study {research_id!r} is not registered in the V2 engine registry")
    spec = rec["spec"]
    sp = spec["spec"]
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / research_id
    exp_path = out_dir / "experiments.json"
    run_summary_p = out_dir / "run_summary.json"
    experiments = []
    if exp_path.exists():
        experiments = json.loads(exp_path.read_text(encoding="utf-8")).get("experiments") or []
    init_workspace(
        store, research_id,
        question=sp.get("question"), hypothesis=sp.get("hypothesis"),
        research_stage=sp.get("research_stage", "EXPLORATORY"),
        metadata={"imported_from_study": research_id},
    )
    period = (sp.get("experiments", {}).get("periods") or [{}])[0]
    if elapsed_seconds is None and run_summary_p.exists():
        try:
            elapsed_seconds = json.loads(run_summary_p.read_text(encoding="utf-8")).get("elapsed_seconds")
        except Exception:  # noqa: BLE001
            elapsed_seconds = None
    study_elapsed = float(elapsed_seconds) if isinstance(elapsed_seconds, (int, float)) else None
    created = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    baseline_by_period: dict[str, str] = {}
    for idx, e in enumerate(experiments):
        name = str(e.get("name") or "experiment")
        period_name = str(e.get("period") or "full")
        raw_id = f"{research_id}__{name}"
        if period_name and period_name not in ("full", "None", ""):
            raw_id += f"__{period_name}"
        eid = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in raw_id)
        if eid in seen_ids:
            suffix = e.get("experiment_id") or f"idx{idx}"
            eid = f"{eid}__{suffix}"
            eid = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(eid))
        while eid in seen_ids:
            eid = f"{eid}__{idx}"
        seen_ids.add(eid)
        from quantlab.engine import external_factors as extf

        ext_feats = extf.iter_external_features(spec)
        ext_primary = ext_feats[0][1] if ext_feats else None
        ext_prov = [
            {"feature": fn, **{k: ext.get(k) for k in (
                "research_id", "factor_id", "factor_version", "factor_run_id", "definition_type",
                "source_type", "code_hash", "metadata_hash", "content_hash", "data_version",
                "as_of", "values_sha256", "validation_evidence_sha256", "validation_status",
                "approved", "approval_id", "validation_warnings", "duplicate_factor_evidence",
            )}}
            for fn, ext in ext_feats
        ]
        payload = {
            "experiment_id": eid,
            "experiment_name": e.get("name"),
            "parent_experiment_id": None,
            "question": sp.get("question"),
            "hypothesis": sp.get("hypothesis"),
            "factor_definition": {
                "features": sp.get("features"), "signals": sp.get("signals"),
                "transformations": sp.get("transformations"),
                **({"external_factor_provenance": ext_prov} if ext_prov else {}),
            },
            **(
                {
                    "factor_research_id": ext_primary.get("research_id"),
                    "factor_id": ext_primary.get("factor_id"),
                    "factor_version": ext_primary.get("factor_version"),
                    "factor_code_hash": ext_primary.get("code_hash"),
                    "factor_metadata_hash": ext_primary.get("metadata_hash"),
                    "factor_content_hash": ext_primary.get("content_hash"),
                    "factor_definition_type": ext_primary.get("definition_type"),
                    "factor_source_type": ext_primary.get("source_type"),
                    "factor_values_sha256": ext_primary.get("values_sha256"),
                    "factor_run_id": ext_primary.get("factor_run_id"),
                    "factor_parameters": ext_primary.get("parameters") or {},
                    "factor_validation_warnings": list(ext_primary.get("validation_warnings") or []),
                    "factor_duplicate_factor_evidence": ext_primary.get("duplicate_factor_evidence"),
                }
                if ext_primary else {}
            ),
            "dataset_version": sp.get("data", {}).get("version"),
            "universe_definition": sp.get("universe"),
            "strategy_parameters": {"portfolio": sp.get("portfolio"), "execution": sp.get("execution"), "experiment": e.get("name")},
            "transaction_cost_model": sp.get("costs"),
            "benchmark": sp.get("benchmarks"),
            "random_seed": sp.get("resources", {}).get("random_seed"),
            "train_period": None,
            "validation_period": {"walk_forward": sp.get("validation", {}).get("walk_forward")},
            "test_period": {
                "start": next((p.get("start") for p in (sp.get("experiments", {}).get("periods") or []) if p.get("name") == period_name), period.get("start")),
                "end": next((p.get("end") for p in (sp.get("experiments", {}).get("periods") or []) if p.get("name") == period_name), period.get("end")),
                "name": period_name,
            },
            "execution_time_seconds": study_elapsed,
            "status": "SUCCEEDED" if e.get("status") == "ok" else str(e.get("status") or "FAILED").upper(),
            "metrics": e.get("metrics") or {},
            "warnings": ([f"error: {e.get('error')}"] if e.get("error") else [])
            + (["execution_time_seconds is the total study runtime shared across expanded experiments"] if study_elapsed is not None and len(experiments) > 1 else []),
            "artifacts": [str(out_dir / "report" / "report.json"), str(out_dir / "run_summary.json")]
            + ([str(ext_primary.get("values_path"))] if ext_primary and ext_primary.get("values_path") else []),
            "conclusion": _auto_conclusion(e, period_name),
            "error": e.get("error"),
            "study_id": research_id,
            "research_stage": sp.get("research_stage"),
            "config_hash": e.get("config_hash"),
            "portfolio_config_hash": e.get("portfolio_config_hash"),
            "effective_spec_hash": e.get("effective_spec_hash"),
            "overrides": e.get("overrides"),
            "effective_transformations": e.get("effective_transformations"),
            "effective_signal_feature": e.get("effective_signal_feature"),
            "raw_metrics": {"yearly_returns": e.get("yearly_returns"), "active_plus": e.get("active_plus")},
        }
        if e.get("name") == "baseline":
            baseline_by_period[period_name] = eid
        parent = baseline_by_period.get(period_name)
        if payload["parent_experiment_id"] is None and parent is not None and eid != parent:
            payload["parent_experiment_id"] = parent
        try:
            created.append(create_experiment(store, research_id, payload=payload))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{eid}: {type(exc).__name__}: {exc}")
    if run_summary_p.exists() and not created and not errors:
        summary = json.loads(run_summary_p.read_text(encoding="utf-8"))
        created.append(create_experiment(store, research_id, name="study", payload={
            "experiment_id": f"{research_id}__study",
            "study_id": research_id,
            "metrics": {"n_experiments": summary.get("n_experiments"), "elapsed_seconds": summary.get("elapsed_seconds")},
            "artifacts": [str(out_dir / "run_summary.json")],
            "status": "SUCCEEDED" if summary.get("status") == "COMPLETED" else str(summary.get("status")),
        }))
    warnings = [f"experiment ingestion error(s): {'; '.join(errors[:5])}"] if errors else []
    return {
        "research_id": research_id,
        "data_version": sp.get("data", {}).get("version"),
        "imported": len(created),
        "experiment_ids": [c["experiment_id"] for c in created],
        "errors": errors,
        "warnings": warnings,
        "workspace": str(research_workspace_dir(store, research_id)),
    }


__all__ = [
    "compare_experiment_records",
    "create_experiment",
    "find_experiment_record",
    "import_study_experiments",
    "list_experiment_records",
    "record_failed_experiment",
    "reproduce_experiment_record",
    "show_experiment_record",
]
