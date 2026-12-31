"""Unified Run Manifest / version provenance (Phase 8.3.2).

Each recorded run produces one immutable JSON manifest under
``<artifacts>/run_manifests/<run_id>.json``.  The manifest distinguishes four
versions that are easy to conflate:

* ``task_execution_version`` — code version that executed the task (captured
  from the process-start snapshot at record time);
* ``data_generation_version`` — ``data_version`` of the warehouse snapshot the
  task read (NOT the code version);
* ``report_generation_version`` — code version that generated any report;
* ``current_service_version`` — the currently running service version at the
  time the manifest was read/recorded (never substituted for the task version).

Historical runs are never retroactively assigned a code version.  Manifests
derived from historical rows are explicitly labelled ``inferred: true`` with
``version_provenance.task_execution_version = "UNKNOWN"`` (or ``RECORDED`` where
the row itself stored a code hash, e.g. daily observations) and include the
evidence used.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.operations.runtime_identity import (
    EXECUTION_MODEL_VERSION,
    compute_runtime_identity,
    process_identity,
)
from quantlab.paper.util import atomic_write_text, iso_ts

MANIFEST_SCHEMA = "quantlab.run_manifest.v1"
MANIFEST_DIR = "run_manifests"


def manifest_dir(store: Any) -> Path:
    """Pure path builder (read-only callers must never create directories)."""
    try:
        arts = Path(store.settings.artifacts_dir)
    except Exception:  # noqa: BLE001
        arts = Path("artifacts")
    return arts / MANIFEST_DIR


def _path(store: Any, run_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(run_id))[:180]
    return manifest_dir(store) / f"{safe}.json"


def _ensure_manifest_dir(store: Any) -> Path:
    d = manifest_dir(store)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return iso_ts()


def current_service_version(store: Any = None, frontend_dir: Path | str | None = None) -> dict[str, Any]:
    try:
        ri = compute_runtime_identity(store, frontend_dir=frontend_dir)
        return {
            "code_version": ri.get("code_version"),
            "process_start_commit": ri.get("process_start_commit"),
            "build_id": ri.get("build_id"),
            "consistency_state": ri.get("consistency_state"),
            "source_head_commit": ri.get("source_head_commit"),
            "captured_at": ri.get("generated_at"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"code_version": None, "consistency_state": "UNKNOWN", "error": type(exc).__name__}


def record_run_manifest(
    store: Any,
    *,
    run_id: str,
    run_type: str,
    trigger: str,
    status: str,
    start_time: str | None = None,
    end_time: str | None = None,
    code_version: str | None = None,
    code_commit: str | None = None,
    data_version: str | None = None,
    strategy_version: str | None = None,
    config_hash: str | None = None,
    execution_model_version: str | None = None,
    report_generation_version: str | None = None,
    input_snapshot: dict[str, Any] | None = None,
    output_artifacts: list[Any] | None = None,
    warnings: list[str] | None = None,
    error_reason: str | None = None,
    update: bool = False,
    inferred: bool = False,
    version_provenance: dict[str, str] | None = None,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record (or update append-only) a run manifest.  Historical manifests are never overwritten."""
    p = _path(store, run_id)
    existing = None
    if p.exists():
        with contextlib.suppress(Exception):
            existing = json.loads(p.read_text(encoding="utf-8"))
    proc = process_identity()
    proc_commit = proc.get("process_start_commit")
    proc_code = f"{proc.get('package_version', 'unknown')}+{str(proc_commit or 'unknown')[:12]}"
    exec_code = code_version or proc_code
    exec_commit = code_commit or (proc_commit if code_version is None else None)
    provenance = {
        "task_execution_version": "RECORDED" if (not inferred or code_version) else "UNKNOWN",
        "data_generation_version": "RECORDED" if data_version else "UNKNOWN",
        "report_generation_version": "RECORDED" if report_generation_version else "NOT_APPLICABLE",
        "current_service_version": "RECORDED",
    }
    if execution_model_version == "UNKNOWN":
        provenance.setdefault("execution_model_version", "UNKNOWN")
    if version_provenance:
        provenance.update(version_provenance)
    version_block = {
        "task_execution_version": exec_code,
        "task_execution_commit": exec_commit,
        "task_execution_source": "PROCESS_START_SNAPSHOT" if not inferred and code_version is None else ("RECORDED" if code_version else "UNKNOWN"),
        "data_generation_version": data_version,
        "report_generation_version": report_generation_version,
        "execution_model_version": execution_model_version or EXECUTION_MODEL_VERSION,
        "current_service_version": current_service_version(store),
    }
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "run_id": run_id,
        "run_type": run_type,
        "trigger": trigger,
        "start_time": start_time,
        "end_time": end_time,
        "status": status,
        "code_version": exec_code,
        "code_commit": exec_commit,
        "data_version": data_version,
        "strategy_version": strategy_version,
        "config_hash": config_hash,
        "execution_model_version": execution_model_version or EXECUTION_MODEL_VERSION,
        "input_snapshot": input_snapshot or {},
        "output_artifacts": output_artifacts or [],
        "warnings": warnings or [],
        "error_reason": error_reason,
        "versions": version_block,
        "version_provenance": provenance,
        "inferred": bool(inferred),
        "evidence": evidence or {},
        "created_at": _now(),
        "immutable": True,
    }
    if existing is not None:
        if not update:
            out = dict(existing)
            out["manifest_reused"] = True
            return out
        cur_warnings = warnings if warnings is not None else existing.get("warnings", [])
        cur_error = error_reason if error_reason is not None else existing.get("error_reason")
        cur_outputs = output_artifacts if output_artifacts is not None else existing.get("output_artifacts", [])
        cur_snapshot = input_snapshot if input_snapshot is not None else existing.get("input_snapshot", {})
        # idempotent: repeated post-run/recovery with identical outcome must not append duplicate revisions
        unchanged = (
            existing.get("status") == status
            and existing.get("end_time") == (end_time if end_time is not None else existing.get("end_time"))
            and list(existing.get("warnings") or []) == list(cur_warnings or [])
            and existing.get("error_reason") == cur_error
            and list(existing.get("output_artifacts") or []) == list(cur_outputs or [])
            and existing.get("input_snapshot") == cur_snapshot
            and existing.get("code_version") == exec_code
        )
        if unchanged:
            out = dict(existing)
            out["manifest_reused"] = True
            return out
        # append-only update: preserve original immutable fields and record revision
        merged = dict(existing)
        revs = list(existing.get("updates") or [])
        revs.append({
            "at": _now(), "status": status, "end_time": end_time,
            "warnings": warnings if warnings is not None else existing.get("warnings", []),
            "error_reason": error_reason if error_reason is not None else existing.get("error_reason"),
            "output_artifacts": output_artifacts if output_artifacts is not None else existing.get("output_artifacts", []),
            "code_version_at_update": exec_code,
            "current_service_version": version_block["current_service_version"],
            "input_snapshot": input_snapshot or existing.get("input_snapshot") or {},
        })
        merged.update({
            "status": status,
            "end_time": end_time if end_time is not None else existing.get("end_time"),
            "warnings": warnings if warnings is not None else existing.get("warnings", []),
            "error_reason": error_reason if error_reason is not None else existing.get("error_reason"),
            "output_artifacts": output_artifacts if output_artifacts is not None else existing.get("output_artifacts", []),
            "input_snapshot": input_snapshot if input_snapshot is not None else existing.get("input_snapshot", {}),
            "updates": revs,
            "updated_at": _now(),
        })
        _ensure_manifest_dir(store)
        atomic_write_text(p, json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
        return merged
    _ensure_manifest_dir(store)
    atomic_write_text(p, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return manifest


def read_run_manifest(store: Any, run_id: str) -> dict[str, Any] | None:
    p = _path(store, run_id)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def list_recorded_manifests(store: Any, *, limit: int = 100) -> list[dict[str, Any]]:
    d = manifest_dir(store)
    if not d.exists():
        return []
    files = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[dict[str, Any]] = []
    for p in files[:limit]:
        with contextlib.suppress(Exception):
            m = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(m, dict):
                out.append(m)
    return out


def _infer_daily_run_manifests(store: Any) -> list[dict[str, Any]]:
    """Build INFERRED manifests from historical daily_runs rows (never written, never fabricated versions)."""
    out: list[dict[str, Any]] = []
    try:
        db = Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"
    except Exception:  # noqa: BLE001
        return out
    if not db.exists():
        return out
    from quantlab.paper.db import read_only_uri

    try:
        con = sqlite3.connect(read_only_uri(db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute("SELECT run_id, run_date, mode, status, started_at, finished_at, config_hash, data_version, error, meta_json FROM daily_runs ORDER BY run_date DESC LIMIT 50").fetchall()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        meta: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            meta = json.loads(r["meta_json"] or "{}")
        recorded = meta.get("code_version") or meta.get("git_commit") or meta.get("process_start_commit")
        out.append({
            "schema": MANIFEST_SCHEMA,
            "run_id": r["run_id"],
            "run_type": "DAILY_RUN",
            "trigger": "daily_pipeline",
            "start_time": r["started_at"],
            "end_time": r["finished_at"],
            "status": r["status"],
            "code_version": recorded or "UNKNOWN",
            "code_commit": recorded if recorded else None,
            "data_version": r["data_version"],
            "strategy_version": None,
            "config_hash": r["config_hash"],
            "execution_model_version": "UNKNOWN",
            "input_snapshot": {"mode": r["mode"], "run_date": r["run_date"], "data_version": r["data_version"], "n_steps_completed": meta.get("n_steps_completed"), "protocol": meta.get("protocol")},
            "output_artifacts": [],
            "warnings": [],
            "error_reason": r["error"],
            "versions": {
                "task_execution_version": recorded or "UNKNOWN",
                "data_generation_version": r["data_version"],
                "report_generation_version": None,
                "execution_model_version": "UNKNOWN",
            },
            "version_provenance": {
                "task_execution_version": "RECORDED" if recorded else "UNKNOWN",
                "data_generation_version": "RECORDED" if r["data_version"] else "UNKNOWN",
                "execution_model_version": "UNKNOWN",
                "strategy_version": "UNKNOWN",
            },
            "inferred": True,
            "evidence": {
                "source": "paper.sqlite daily_runs row",
                "note": (
                    "historical daily_runs row stored no code_version, execution_model_version or strategy_version; "
                    "these are UNKNOWN (never inferred from the current service version); protocol is preserved in input_snapshot.protocol"
                ) if not recorded else "code_version recorded in daily_runs meta_json; execution model / strategy version not recorded separately",
            },
            "immutable": True,
        })
    return out


def _infer_daily_observation_manifests(store: Any) -> list[dict[str, Any]]:
    """Build INFERRED manifests for V3 daily observations (rows carry data_version + code_version hash)."""
    out: list[dict[str, Any]] = []
    try:
        db = Path(store.settings.artifacts_dir) / "paper" / "daily_observation" / "daily.sqlite"
    except Exception:  # noqa: BLE001
        return out
    if not db.exists():
        return out
    from quantlab.paper.db import read_only_uri

    try:
        con = sqlite3.connect(read_only_uri(db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                "SELECT signal_date, target_execution_date, MIN(data_version) data_version, MIN(code_version) code_version, "
                "MIN(strategy_version) strategy_version, MIN(computed_at) computed_at, MAX(created_at) created_at, COUNT(*) n "
                "FROM daily_observations GROUP BY signal_date, target_execution_date"
            ).fetchall()
            evals = {str(r[0]): int(r[1]) for r in con.execute("SELECT signal_date, COUNT(*) FROM daily_evaluations e LEFT JOIN daily_observations o USING(observation_id) GROUP BY signal_date").fetchall()}
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        sd = str(r["signal_date"])[:10]
        n_eval = int(evals.get(sd, 0))
        out.append({
            "schema": MANIFEST_SCHEMA,
            "run_id": f"daily_observation_{sd}",
            "run_type": "FORWARD_EVALUATION",
            "trigger": "daily_observation",
            "start_time": r["computed_at"],
            "end_time": r["created_at"],
            "status": "EVALUATED" if n_eval >= int(r["n"]) and n_eval > 0 else ("PARTIALLY_EVALUATED" if n_eval > 0 else "FROZEN"),
            "code_version": r["code_version"],
            "code_commit": None,
            "data_version": r["data_version"],
            "strategy_version": r["strategy_version"],
            "config_hash": None,
            "execution_model_version": "UNKNOWN",
            "input_snapshot": {"signal_date": sd, "target_execution_date": r["target_execution_date"], "frozen_count": int(r["n"]), "evaluated_count": n_eval},
            "output_artifacts": [f"daily_observations/{sd}"],
            "warnings": [],
            "error_reason": None,
            "versions": {"task_execution_version": r["code_version"], "data_generation_version": r["data_version"], "report_generation_version": None, "execution_model_version": "UNKNOWN"},
            "version_provenance": {"task_execution_version": "RECORDED", "data_generation_version": "RECORDED", "execution_model_version": "UNKNOWN", "strategy_version": "RECORDED" if r["strategy_version"] else "UNKNOWN"},
            "inferred": True,
            "evidence": {"source": "daily_observation daily.sqlite rows (code_version/data_version columns recorded at freeze time)"},
            "immutable": True,
        })
    return out


def collect_run_manifests(store: Any, *, limit: int = 30, include_inferred: bool = True) -> dict[str, Any]:
    recorded = list_recorded_manifests(store, limit=limit)
    seen = {str(m.get("run_id")) for m in recorded}
    inferred: list[dict[str, Any]] = []
    if include_inferred:
        for m in _infer_daily_run_manifests(store) + _infer_daily_observation_manifests(store):
            if str(m.get("run_id")) not in seen:
                inferred.append(m)
                seen.add(str(m.get("run_id")))
    inferred = inferred[:limit]
    return {
        "schema": "quantlab.run_manifest_index.v1",
        "generated_at": _now(),
        "recorded_count": len(recorded),
        "inferred_count": len(inferred),
        "recorded": recorded[:limit],
        "inferred": inferred,
        "items": (recorded + inferred)[:limit],
        "note": "inferred historical manifests never fabricate unknown code versions; they carry evidence and UNKNOWN/RECORDED provenance",
    }


def manifests_headline(store: Any, *, limit: int = 8) -> dict[str, Any]:
    idx = collect_run_manifests(store, limit=limit)
    summary = []
    for m in idx["items"][:limit]:
        summary.append({
            "run_id": m.get("run_id"), "run_type": m.get("run_type"), "trigger": m.get("trigger"),
            "status": m.get("status"), "start_time": m.get("start_time"), "end_time": m.get("end_time"),
            "code_version": m.get("code_version"), "data_version": m.get("data_version"),
            "strategy_version": m.get("strategy_version"), "config_hash": m.get("config_hash"),
            "execution_model_version": m.get("execution_model_version"),
            "task_execution_version_provenance": (m.get("version_provenance") or {}).get("task_execution_version"),
            "execution_model_version_provenance": (m.get("version_provenance") or {}).get("execution_model_version"),
            "report_generation_version": (m.get("versions") or {}).get("report_generation_version"),
            "inferred": bool(m.get("inferred")),
            "warnings_count": len(m.get("warnings") or []),
            "error_reason": m.get("error_reason"),
        })
    return {"schema": "quantlab.run_manifest_headline.v1", "recorded_count": idx["recorded_count"], "inferred_count": idx["inferred_count"], "items": summary}


__all__ = [
    "MANIFEST_SCHEMA", "manifest_dir", "record_run_manifest", "read_run_manifest",
    "list_recorded_manifests", "collect_run_manifests", "manifests_headline", "current_service_version",
]
