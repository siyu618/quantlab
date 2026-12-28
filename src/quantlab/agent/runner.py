"""Study runner: wires registered plan → workflow DAG → artifacts → status."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.agent import report as report_mod
from quantlab.agent import review as review_mod
from quantlab.agent import spec as spec_mod
from quantlab.agent.workflow import (
    Step,
    implementation_fingerprint,
    list_runs,
    load_run,
    run_workflow,
    step_cache_key,
)
from quantlab.errors import QuantlabError


def study_steps(store: Any, research_id: str, version: int | None = None) -> list[Step]:
    """Legacy V1 plans have no research-id dispatch.

    Production execution of Phase 4.1 studies goes through the generic
    compiler/executor (Research Spec V2, ``apiVersion: quantlab/v2``); there is
    no per-study Python dispatch by research_id.
    """
    study = spec_mod.load_study(store, research_id, version)
    if isinstance(study.get("plan"), dict) and study["plan"].get("apiVersion") == "quantlab/v2":
        raise QuantlabError(
            f"study {research_id!r} is a Research Spec V2 plan; use the generic engine commands "
            "(quantlab research compile/plan/run --study-id ...)"
        )
    raise QuantlabError(
        f"no generic implementation for legacy V1 plan {research_id!r}; migrate to Research Spec V2 "
        "(apiVersion: quantlab/v2) — production execution does not dispatch by research_id"
    )


def plan_study(store: Any, research_id: str, version: int | None = None) -> dict[str, Any]:
    study = spec_mod.load_study(store, research_id, version)
    steps = study_steps(store, research_id, version)
    order = [s.name for s in steps]
    dv = spec_mod.current_data_version(store)
    fp = implementation_fingerprint()
    return {
        "research_id": research_id,
        "version": study["version"],
        "plan_hash": study["plan_hash"],
        "status": study["status"],
        "data_version": dv,
        "implementation_fingerprint": fp,
        "steps": [
            {
                "name": s.name,
                "deps": list(s.deps),
                "description": s.description,
                "recoverable": s.recoverable,
                "cacheable": s.cacheable,
                "cache_key": step_cache_key(step_name=s.name, plan=study["plan"], data_version=dv, code_fingerprint=fp),
            }
            for s in steps
        ],
        "order": order,
    }


def run_study(
    store: Any,
    research_id: str,
    *,
    version: int | None = None,
    run_id: str | None = None,
    dry_run: bool = False,
    resume: bool = True,
    force: bool = False,
    max_workers: int = 1,
) -> dict[str, Any]:
    study = spec_mod.load_study(store, research_id, version)
    steps = study_steps(store, research_id, version)
    plan = dict(study["plan"])
    plan["_version"] = int(study["version"])
    plan["version"] = int(study["version"])
    plan["plan_hash"] = study["plan_hash"]
    if not dry_run and study["status"] not in ("REGISTERED", "RUNNING", "BLOCKED", "COMPLETED", "REVIEWED", "INCONCLUSIVE", "REJECTED", "ARCHIVED"):
        raise QuantlabError(f"study {research_id} status {study['status']} cannot run (register first)")
    if study["status"] in ("DRAFT",):
        raise QuantlabError(f"study {research_id} is DRAFT; register it before running")
    if force and not dry_run:
        import contextlib

        runs_dir = Path(store.settings.artifacts_dir) / "research" / "phase4" / research_id / "runs"
        if runs_dir.exists():
            for f in list(runs_dir.glob("*.json")) + list(runs_dir.glob("*.parquet")):
                with contextlib.suppress(OSError):
                    f.unlink()
    if not dry_run:
        spec_mod.set_study_status(store, research_id, "RUNNING", int(study["version"]))
    res = run_workflow(
        store,
        research_id=research_id,
        version=int(study["version"]),
        plan=plan,
        steps=steps,
        context={"study": study},
        run_id=run_id,
        dry_run=dry_run,
        resume=resume,
        force=force,
        max_workers=max_workers,
    )
    if not dry_run:
        if res["status"] == "COMPLETED":
            # if a review record exists use REVIEWED else COMPLETED
            rv = review_mod.review_state(store, research_id, int(study["version"]))
            new_status = "REVIEWED" if rv.get("status") == "reviewed" else "COMPLETED"
            spec_mod.set_study_status(store, research_id, new_status, int(study["version"]))
        elif res["status"] in ("FAILED", "BLOCKED", "CANCELLED"):
            spec_mod.set_study_status(store, research_id, "BLOCKED", int(study["version"]))
    return res


def study_status(store: Any, research_id: str, version: int | None = None, run_id: str | None = None) -> dict[str, Any]:
    study = spec_mod.load_study(store, research_id, version)
    run = None
    if run_id:
        run = load_run(store, run_id=run_id)
    else:
        runs = list_runs(store, research_id)
        if runs:
            run = load_run(store, run_id=runs[0]["run_id"])
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4" / research_id
    qg = None
    p = out_dir / "quality_gate.json"
    if p.exists():
        try:
            qg = json.loads(p.read_text(encoding="utf-8"))
            qg = {"overall_status": qg.get("overall_status"), "formal_alpha_allowed": qg.get("formal_alpha_allowed"), "failed_checks": qg.get("failed_checks"), "warning_checks": qg.get("warning_checks")}
        except Exception:  # noqa: BLE001
            qg = None
    rv = review_mod.review_state(store, research_id, study["version"])
    return {
        "research_id": research_id,
        "version": study["version"],
        "plan_hash": study["plan_hash"],
        "status": study["status"],
        "research_stage": study["plan"].get("research_stage"),
        "title": study["title"],
        "registered_at": study.get("registered_at"),
        "data_version": study["plan"].get("data_version"),
        "latest_run": {
            "run_id": run.get("run_id"),
            "status": run.get("status"),
            "started_at": run.get("started_at"),
            "finished_at": run.get("finished_at"),
            "elapsed_seconds": run.get("elapsed_seconds"),
            "peak_memory_mb": run.get("peak_memory_mb"),
            "n_experiments": run.get("n_experiments"),
            "error": run.get("error"),
            "steps": [
                {"step": s.get("step_name"), "status": s.get("status"), "duration_seconds": s.get("duration_seconds"), "attempts": s.get("attempts"), "gate": s.get("gate"), "error": s.get("error")}
                for s in (run.get("steps") or [])
            ],
        } if run else None,
        "quality_gate": qg,
        "review": {"status": rv.get("status"), "verdict": rv.get("verdict"), "reviewer_role": rv.get("reviewer_role"), "independent_context": rv.get("independent_context")},
        "report": {
            "html": str(out_dir / "report" / "report.html") if (out_dir / "report" / "report.html").exists() else None,
            "markdown": str(out_dir / "report" / "report.md") if (out_dir / "report" / "report.md").exists() else None,
            "json": str(out_dir / "report" / "report.json") if (out_dir / "report" / "report.json").exists() else None,
        },
        "artifacts_dir": str(out_dir),
    }


def study_show(store: Any, research_id: str, version: int | None = None) -> dict[str, Any]:
    st = study_status(store, research_id, version)
    st["plan"] = spec_mod.load_study(store, research_id, version)["plan"]
    return st


def study_compare(store: Any, id_a: str, id_b: str) -> dict[str, Any]:
    cmp = spec_mod.compare_studies(store, id_a, id_b)
    sa = study_status(store, id_a)
    sb = study_status(store, id_b)
    out = {}
    for rid in (id_a, id_b):
        out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4" / rid
        p = out_dir / "report_payload.json"
        if p.exists():
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
                out[rid] = {
                    "conclusion": payload.get("conclusion") or payload.get("executive_summary"),
                    "headline": ((payload.get("nav_series") or {}).get("table") or {}).get("rows", [])[:5],
                    "quality_gate": (payload.get("quality_gate") or {}).get("overall_status"),
                    "review": (payload.get("independent_review") or {}).get("status"),
                }
            except Exception:  # noqa: BLE001
                pass
    return {
        "research_a": cmp["research_a"],
        "research_b": cmp["research_b"],
        "different_fields": cmp["different_fields"],
        "diffs": cmp["diffs"],
        "same_question": cmp["same_question"],
        "same_stage": cmp["same_stage"],
        "status_a": sa.get("status"),
        "status_b": sb.get("status"),
        "conclusions": out,
    }


def regenerate_report(store: Any, research_id: str, output: str | Path | None = None) -> dict[str, Any]:
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4" / research_id
    payload_path = out_dir / "report_payload.json"
    study = spec_mod.load_study(store, research_id)
    plan = dict(study["plan"])
    plan["version"] = study["version"]
    plan["plan_hash"] = study["plan_hash"]
    plan["_version"] = study["version"]
    if not payload_path.exists():
        raise QuantlabError(f"report payload not found for {research_id}")
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    # Always refresh independent review state from the SQLite review registry so a review
    # recorded after the workflow run is reflected on regeneration.
    rv = review_mod.review_state(store, research_id, int(study["version"]))
    if rv.get("status") == "reviewed" or "independent_review" not in payload:
        payload["independent_review"] = rv
    payload_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    res = report_mod.write_report(payload, out_dir / "report")
    if output is not None:
        out_p = Path(output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        html_p = out_dir / "report" / "report.html"
        out_p.write_bytes(html_p.read_bytes())
        res["artifacts"]["output_copy"] = str(out_p)
    return res


def reproduce_study(store: Any, research_id: str, *, version: int | None = None, fresh: bool = False, mode: str | None = None) -> dict[str, Any]:
    """Reproduce a legacy V1 study from artifacts with explicit classification.

    Classes: IDENTICAL / NUMERICALLY_EQUIVALENT / DIFFERENT / MISSING_ARTIFACT /
    INVALID / FAILED.  Identical requires all necessary artifacts present,
    valid and all comparisons passing; missing artifacts never count as
    identical.  ``fresh=True`` (or mode='full') is INVALID for legacy V1 plans:
    they have no generic implementation and must be migrated to Spec V2.
    """
    study = spec_mod.load_study(store, research_id, version)
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase4" / research_id
    required = [out_dir / "report" / "report.json", out_dir / "report" / "report.html", out_dir / "backtest.json"]
    missing = [str(p) for p in required if not p.exists() or p.stat().st_size == 0]
    if missing:
        return {
            "research_id": research_id, "version": study["version"], "classification": "MISSING_ARTIFACT",
            "identical": False, "mode": "report_regeneration" if not fresh else "full_uncached_recompute",
            "missing_artifacts": missing, "diffs": [], "reason": f"{len(missing)} required artifact(s) missing",
            "steps_cached": [], "plan_hash": study["plan_hash"],
        }
    if fresh or mode == "full":
        return {
            "research_id": research_id, "version": study["version"], "classification": "INVALID",
            "identical": False, "mode": "full_uncached_recompute", "diffs": ["legacy V1 plan has no generic implementation; migrate to Research Spec V2"],
            "reason": "legacy V1 plan cannot be recomputed by the generic engine", "steps_cached": [], "plan_hash": study["plan_hash"],
        }
    before_report = (out_dir / "report" / "report.json").read_bytes()
    before_bt = json.loads((out_dir / "backtest.json").read_text(encoding="utf-8"))
    try:
        regenerate_report(store, research_id, version=version)
    except Exception as exc:  # noqa: BLE001
        return {
            "research_id": research_id, "version": study["version"], "classification": "FAILED",
            "identical": False, "mode": "report_regeneration", "diffs": [f"{type(exc).__name__}: {exc}"],
            "reason": str(exc), "steps_cached": [], "plan_hash": study["plan_hash"],
        }
    after_report = (out_dir / "report" / "report.json").read_bytes()
    after_bt = json.loads((out_dir / "backtest.json").read_text(encoding="utf-8"))
    if before_report == after_report and before_bt == after_bt:
        cls = "IDENTICAL"
    elif before_report != after_report or before_bt != after_bt:
        cls = "DIFFERENT"
    else:
        cls = "NUMERICALLY_EQUIVALENT"
    diffs = []
    if before_report != after_report:
        diffs.append("report.json changed")
    if before_bt != after_bt:
        diffs.append("backtest.json changed")
    return {
        "research_id": research_id,
        "version": study["version"],
        "classification": cls,
        "identical": cls == "IDENTICAL",
        "mode": "report_regeneration",
        "steps_cached": [],
        "diffs": diffs,
        "reason": None if cls == "IDENTICAL" else "; ".join(diffs),
        "plan_hash": study["plan_hash"],
    }
