"""Isolated research workspace scaffolding and experiment records.

Directory isolation is **not** an OS-level security sandbox.  Writes made by
this module are scoped to ``<artifacts>/research/<research_id>/``; formal data
(``data/``), paper/forward databases and completed experiment records are never
modified.  Only reviewed research code / controlled operators should be run.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from quantlab.timeutil import now_iso

WORKSPACE_SCHEMA = "quantlab.research_workspace.v1"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,80}$")
_SUBDIRS = (
    "code", "configs", "runs", "metrics", "reports", "logs", "experiments",
    "factors", "tests", "execution",
)

REQUIRED_EXPERIMENT_FIELDS = (
    "research_id",
    "experiment_id",
    "parent_experiment_id",
    "question",
    "hypothesis",
    "factor_definition",
    "dataset_version",
    "universe_definition",
    "code_version",
    "strategy_parameters",
    "transaction_cost_model",
    "benchmark",
    "random_seed",
    "train_period",
    "validation_period",
    "test_period",
    "execution_time_seconds",
    "status",
    "metrics",
    "warnings",
    "artifacts",
    "conclusion",
    "created_at",
)


def _artifacts_root(store: Any) -> Path:
    return Path(store.settings.artifacts_dir)


def _data_root(store: Any) -> Path:
    return Path(store.settings.data_dir)


def guard_research_id(research_id: str) -> str:
    rid = str(research_id or "").strip()
    if rid in ("phase4_1", "phase4", "phase3", "phase3_5", "phase5", "phase6", "papers"):
        raise ValueError(f"research_id {rid!r} is reserved for an existing platform namespace")
    if not _ID_RE.match(rid):
        raise ValueError(
            "research_id must match ^[A-Za-z0-9][A-Za-z0-9_.-]{1,80}$ (letters/digits/._- only)"
        )
    return rid


def research_workspace_dir(store: Any, research_id: str) -> Path:
    """Return ``<artifacts>/research/<research_id>`` after path-safety checks."""
    rid = guard_research_id(research_id)
    art = _artifacts_root(store).resolve()
    data = _data_root(store).resolve()
    if art == data or art.is_relative_to(data) or data.is_relative_to(art):
        raise ValueError(
            f"artifacts_dir ({art}) and data_dir ({data}) must be separate paths; "
            "research writes must never overlap the read-only warehouse"
        )
    root = (art / "research").resolve()
    out = (root / rid).resolve()
    if out == root or not out.is_relative_to(root):
        raise ValueError(f"research_id {research_id!r} escapes the research workspace root")
    return out


def experiment_dir(store: Any, research_id: str, experiment_id: str | None = None) -> Path:
    ws = research_workspace_dir(store, research_id)
    base = ws / "experiments"
    if experiment_id is None:
        return base
    safe = guard_research_id(experiment_id)
    out = (base / f"{safe}.json").resolve()
    if not out.is_relative_to(base.resolve()):
        raise ValueError("experiment_id escapes workspace experiments directory")
    return out


def _write_json(path: Path, payload: Any, *, overwrite: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        return
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def _code_version() -> str:
    try:
        from quantlab.operations.runtime_identity import process_identity

        p = process_identity()
        return f"{p.get('package_version', 'unknown')}+{str(p.get('process_start_commit') or 'unknown')[:12]}"
    except Exception:  # noqa: BLE001
        return "unknown"


def _data_version(store: Any) -> str | None:
    try:
        return str(store.compute_data_version(record=False))
    except Exception:  # noqa: BLE001
        return None


def workspace_manifest(store: Any, research_id: str) -> dict[str, Any] | None:
    p = research_workspace_dir(store, research_id) / "manifest.json"
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def init_workspace(
    store: Any,
    research_id: str,
    *,
    question: str | None = None,
    hypothesis: str | None = None,
    research_stage: str = "EXPLORATORY",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create/reuse ``artifacts/research/<research_id>/`` scaffold (idempotent)."""
    ws = research_workspace_dir(store, research_id)
    for sub in _SUBDIRS:
        (ws / sub).mkdir(parents=True, exist_ok=True)
    manifest_path = ws / "manifest.json"
    existing = workspace_manifest(store, research_id)
    dv = _data_version(store)
    if existing is None:
        manifest = {
            "schema": WORKSPACE_SCHEMA,
            "research_id": research_id,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "question": question or "UNSPECIFIED (set before interpreting results)",
            "hypothesis": hypothesis or "UNSPECIFIED (freeze before running)",
            "research_stage": research_stage,
            "data_version": dv,
            "code_version": _code_version(),
            "status": "ACTIVE",
            "isolation": {
                "type": "DIRECTORY_ONLY_NOT_OS_SANDBOX",
                "writes_scoped_to": str(ws),
                "note": (
                    "Research writes are restricted to this directory by code convention; "
                    "formal data/, paper/forward DBs and completed experiments must not be modified. "
                    "This is NOT an OS-level sandbox: run only reviewed research code and controlled operators."
                ),
            },
            "hypothesis_frozen_at": now_iso() if hypothesis else None,
            "experiments": [],
            "specs": [],
            "artifacts": {"dirs": [str(ws / s) for s in _SUBDIRS]},
            "metadata": metadata or {},
        }
        _write_json(manifest_path, manifest)
    else:
        manifest = existing
        changed = False
        if question and manifest.get("question", "").startswith("UNSPECIFIED"):
            manifest["question"] = question
            changed = True
        if hypothesis and manifest.get("hypothesis", "").startswith("UNSPECIFIED"):
            manifest["hypothesis"] = hypothesis
            manifest["hypothesis_frozen_at"] = now_iso()
            changed = True
        if metadata:
            manifest.setdefault("metadata", {}).update(metadata)
            changed = True
        if changed:
            manifest["updated_at"] = now_iso()
            _write_json(manifest_path, manifest)
    hyp_path = ws / "hypothesis.md"
    if not hyp_path.exists():
        hyp_path.write_text(
            "# Hypothesis (freeze before running)\n\n"
            f"- research_id: `{research_id}`\n"
            f"- research_stage: `{research_stage}`\n"
            f"- question: {manifest.get('question')}\n"
            f"- hypothesis: {manifest.get('hypothesis')}\n"
            f"- frozen_at: {manifest.get('hypothesis_frozen_at') or now_iso()}\n\n"
            "All 2016-2025 history is EXPLORATORY unless a prospective protocol was pre-registered.\n",
            encoding="utf-8",
        )
    plan_path = ws / "plan.json"
    if not plan_path.exists():
        _write_json(
            plan_path,
            {
                "schema": "quantlab.research_plan.v1",
                "research_id": research_id,
                "question": manifest.get("question"),
                "hypothesis": manifest.get("hypothesis"),
                "research_stage": research_stage,
                "planned_steps": [],
                "created_at": now_iso(),
            },
        )
    return manifest


def _update_manifest(store: Any, research_id: str, updates: dict[str, Any]) -> None:
    manifest = workspace_manifest(store, research_id)
    if manifest is None:
        manifest = init_workspace(store, research_id)
    manifest.update(updates)
    manifest["updated_at"] = now_iso()
    _write_json(research_workspace_dir(store, research_id) / "manifest.json", manifest)


def _record_fingerprint(record: dict[str, Any]) -> str:
    # wall-clock/volatile run metrics are excluded from content identity so an idempotent
    # rerun of an identical study reuses the existing immutable experiment record cleanly.
    volatile = {
        "created_at", "started_at", "finished_at", "updated_at", "fields_missing",
        "execution_time_seconds",
    }
    core = {k: v for k, v in record.items() if k not in volatile}
    return json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)


def record_workspace_experiment(store: Any, research_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """Persist an immutable experiment record + existing Run Manifest entry."""
    ws = research_workspace_dir(store, research_id)
    manifest = workspace_manifest(store, research_id) or init_workspace(store, research_id)
    eid = str(record["experiment_id"])
    path = experiment_dir(store, research_id, eid)
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = None
        if old is not None and _record_fingerprint(old) == _record_fingerprint(record):
            return old
        raise ValueError(
            f"completed/immutable experiment {eid!r} already exists with different content; "
            "create a new experiment_id (e.g. variant suffix) instead of overwriting"
        )
    # Mirror into the existing Phase 8.3 Run Manifest registry; surface failures in record warnings.
    mirror_error = None
    try:
        from quantlab.operations.run_manifest import record_run_manifest

        record_run_manifest(
            store,
            run_id=eid,
            run_type="RESEARCH_EXPERIMENT",
            trigger="quantlab.lab",
            status=str(record.get("status") or "SUCCEEDED"),
            start_time=record.get("started_at"),
            end_time=record.get("finished_at") or record.get("created_at"),
            code_version=record.get("code_version"),
            data_version=record.get("dataset_version"),
            config_hash=record.get("config_hash"),
            input_snapshot={
                "research_id": research_id,
                "question": record.get("question"),
                "hypothesis": record.get("hypothesis"),
                "factor_definition": record.get("factor_definition"),
                "universe_definition": record.get("universe_definition"),
                "strategy_parameters": record.get("strategy_parameters"),
                "transaction_cost_model": record.get("transaction_cost_model"),
                "benchmark": record.get("benchmark"),
                "random_seed": record.get("random_seed"),
                "test_period": record.get("test_period"),
            },
            output_artifacts=record.get("artifacts") or [],
            warnings=record.get("warnings") or [],
            error_reason=record.get("error"),
        )
    except Exception as exc:  # noqa: BLE001
        mirror_error = f"{type(exc).__name__}: {exc}"
    if mirror_error:
        record = dict(record)
        record["run_manifest_mirror_error"] = mirror_error
        record["warnings"] = [*(record.get("warnings") or []), f"run manifest mirror failed: {mirror_error}"]
    _write_json(path, record, overwrite=False)
    ids = list(manifest.get("experiments") or [])
    if eid not in ids:
        ids.append(eid)
    manifest["experiments"] = ids
    manifest["updated_at"] = now_iso()
    _write_json(ws / "manifest.json", manifest)
    return record


def copy_into_workspace(store: Any, research_id: str, src: Path, subdir: str, name: str | None = None) -> Path:
    """Copy a config/spec/report into the workspace (never modifies src)."""
    ws = research_workspace_dir(store, research_id)
    target_dir = (ws / subdir).resolve()
    if not target_dir.is_relative_to(ws.resolve()):
        raise ValueError("invalid workspace subdir")
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / (name or Path(src).name)
    if Path(src).resolve() != dest.resolve():
        shutil.copy2(src, dest)
    return dest


def remove_workspace(store: Any, research_id: str) -> None:  # pragma: no cover - explicit maintenance helper
    """Explicit removal of a lab workspace (never touches phase4_1 or formal dirs)."""
    ws = research_workspace_dir(store, research_id)
    root = (_artifacts_root(store) / "research").resolve()
    if ws.parent != root or not ws.name == guard_research_id(research_id):
        raise ValueError("refusing to remove path outside lab research workspace")
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(ws)


__all__ = [
    "REQUIRED_EXPERIMENT_FIELDS",
    "WORKSPACE_SCHEMA",
    "copy_into_workspace",
    "experiment_dir",
    "guard_research_id",
    "init_workspace",
    "record_workspace_experiment",
    "remove_workspace",
    "research_workspace_dir",
    "workspace_manifest",
]
