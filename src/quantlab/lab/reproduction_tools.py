"""Discovery, provenance validation and ranking of reproduction evidence.

Only genuine engine-verified reproduction evidence can satisfy ``reproducibility``
PASS: study-linked engine ``cache_verification`` / ``report`` / ``full`` records
written by ``reproduce_research`` (canonical schema/path or legacy CLI output with
engine provenance) or lab study-linked reproductions.  Presence-only artifact checks
are a distinct non-PASS status and never yield a PASS finding.

Evidence sources (read-only):
* canonical engine records under
  ``artifacts/research/phase4_1/reproductions/<research_id>/reproduce*.json``;
* lab workspace reproduction records under ``artifacts/research/<research_id>/metrics``
  (and matched ``*reproduc*.json`` files under metrics/logs/reports);
* shallow non-research artifact dirs containing legacy CLI stdout JSON whose name
  includes ``reproduc``;
* explicit paths passed by the caller (validated with the same provenance rules).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from quantlab.timeutil import now_iso

GENUINE_MODES = {
    "cache_verification", "report_regeneration", "full_uncached_recompute",
    "full", "report",
}
GENUINE_PASS_CLASSES = {"IDENTICAL", "NUMERICALLY_EQUIVALENT"}
PRESENCE_CLASSES = {"PRESENCE_ONLY", "UNVERIFIED", "EVIDENCE_ONLY"}
FAIL_CLASSES = {"DIFFERENT", "MISSING_ARTIFACT", "INVALID", "FAILED"}
_RANK = {
    "IDENTICAL": 5,
    "NUMERICALLY_EQUIVALENT": 4,
    "DIFFERENT": 2,
    "MISSING_ARTIFACT": 1,
    "INVALID": 0,
    "FAILED": -1,
    "PRESENCE_ONLY": -5,
    "UNVERIFIED": -6,
}
_SKIP_TOP_DIRS = {
    "research", "paper", "forward", "backups", "deployments", "papers", "web_agent",
    "models", "models_pre_review_v1", "jobs", "logs", "web", "data_reports",
}


def _parse_timestamp(value: Any) -> float | None:
    if not value:
        return None
    try:
        s = str(value).strip().replace("Z", "+00:00")
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.UTC)
        return d.timestamp()
    except Exception:  # noqa: BLE001
        return None


def _extract_record(path: Path, payload: Any, expected_research_id: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    repro = payload.get("reproduce") if isinstance(payload.get("reproduce"), dict) else payload.get("result") if isinstance(payload.get("result"), dict) else payload
    if not isinstance(repro, dict):
        return None
    classification = repro.get("classification") or (payload.get("metrics") or {}).get("classification") or payload.get("classification")
    if not classification:
        return None
    research_id = (
        repro.get("research_id") or payload.get("research_id")
        or repro.get("study_id") or payload.get("study_id")
    )
    p_str = str(path)
    if research_id and str(research_id) != expected_research_id:
        return None
    if not research_id and expected_research_id not in p_str:
        return None
    mode = repro.get("mode") or payload.get("mode")
    if not mode:
        mode = "report_regeneration" if "report" in path.name else ("full" if "full" in path.name else ("cache_verification" if "cache" in path.name else None))
    schema = payload.get("schema")
    prov_block = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
    source = payload.get("source") or repro.get("source") or prov_block.get("source")
    reproduced_dir = repro.get("reproduced_dir") or prov_block.get("reproduced_dir")
    nodes_cached = repro.get("nodes_cached")
    nodes_computed = repro.get("nodes_computed")
    run_status = repro.get("run_status")
    study_linked = bool(
        payload.get("study_linked") or prov_block.get("study_linked")
        or schema in ("quantlab.reproduction_record.v1", "quantlab.lab_reproduction_record.v1")
        or isinstance(repro.get("study_reproduce"), dict)
        or (repro.get("study_id") and "record_metrics" in repro)
    )
    reason = repro.get("reason")
    classification = str(classification).upper()
    mode_str = str(mode).lower() if mode is not None else ""
    reason_l = str(reason or "").lower()
    # ---- provenance validation (presence-only / unverified evidence is never PASS)
    genuine = False
    provenance = "unverified"
    if classification in PRESENCE_CLASSES or "presence" in mode_str or "presence check only" in reason_l:
        provenance = "presence_only"
    elif mode_str not in GENUINE_MODES:
        provenance = f"non_genuine_mode:{mode}"
    elif schema == "quantlab.reproduction_record.v1" and (source == "engine_registry" or prov_block.get("engine_verified")):
        genuine, provenance = True, "engine_registry"
    elif (
        schema == "quantlab.lab_reproduction_record.v1"
        and (prov_block.get("study_linked") or payload.get("study_linked"))
        and (prov_block.get("engine_verified") or isinstance(repro.get("study_reproduce"), dict))
    ):
        genuine, provenance = True, "lab_study_linked"
    elif reproduced_dir and (
        nodes_cached is not None or nodes_computed is not None or run_status in ("COMPLETED", "FAILED")
    ):
        genuine, provenance = True, "legacy_engine_reproduce_output"
    elif isinstance(repro.get("study_reproduce"), dict) and repro.get("study_id"):
        genuine, provenance = True, "legacy_lab_study_reproduce_output"
    elif source == "engine_registry" and prov_block.get("engine_verified"):
        genuine, provenance = True, "engine_registry"
    # timestamp: explicit recorded_at/finished_at wins; else file mtime
    recorded_at = payload.get("recorded_at") or repro.get("recorded_at") or repro.get("finished_at") or payload.get("finished_at")
    ts = _parse_timestamp(recorded_at)
    ts_source = "recorded_at"
    if ts is None:
        try:
            ts = path.stat().st_mtime
        except OSError:
            ts = 0.0
        ts_source = "file_mtime"
    return {
        "path": str(path),
        "research_id": research_id or expected_research_id,
        "classification": classification,
        "identical": bool(repro.get("identical")) and classification not in PRESENCE_CLASSES,
        "mode": mode,
        "schema": schema,
        "source": source,
        "study_linked": study_linked,
        "genuine": genuine,
        "provenance": provenance,
        "recomputation_performed": bool(genuine and classification in GENUINE_PASS_CLASSES | FAIL_CLASSES),
        "recorded_at": recorded_at,
        "timestamp": float(ts),
        "timestamp_source": ts_source,
        "elapsed_seconds": repro.get("elapsed_seconds"),
        "nodes_computed": nodes_computed,
        "nodes_cached": nodes_cached,
        "run_status": run_status,
        "reproduced_dir": reproduced_dir,
        "diffs": repro.get("diffs") or [],
        "numeric_diffs": repro.get("numeric_diffs") or [],
        "reason": reason,
        "experiment_id": repro.get("experiment_id"),
    }


def _load_file(path: Path, research_id: str) -> dict[str, Any] | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return _extract_record(path, payload, research_id)


def _collect_files(root: Path, *, pattern: str = "*.json", recursive: bool = True, limit: int = 300) -> list[Path]:
    if not root.exists():
        return []
    if root.is_file():
        return [root]
    it = root.rglob(pattern) if recursive else root.glob(pattern)
    out: list[Path] = []
    for p in it:
        if p.is_file():
            out.append(p)
            if len(out) >= limit:
                break
    return out


def discover_reproduction_evidence(
    store: Any, research_id: str, *, extra_paths: list[str | Path] | None = None
) -> dict[str, Any]:
    """Collect provenance-validated reproduction records and select the latest genuine evidence."""
    arts = Path(store.settings.artifacts_dir)
    seen: set[str] = set()
    records: list[dict[str, Any]] = []

    def _add(path: Path) -> None:
        key = str(path.resolve())
        if key in seen:
            return
        seen.add(key)
        rec = _load_file(path, research_id)
        if rec is not None:
            records.append(rec)

    for extra in extra_paths or []:
        p = Path(extra)
        if p.is_dir():
            for f in _collect_files(p, pattern="*.json", recursive=True, limit=100):
                _add(f)
        else:
            _add(p)
    canon_root = arts / "research" / "phase4_1" / "reproductions" / research_id
    for f in _collect_files(canon_root, pattern="reproduce*.json", recursive=True, limit=100):
        _add(f)
    ws = arts / "research" / research_id
    for sub in ("metrics", "logs", "reports"):
        for f in _collect_files(ws / sub, pattern="*.json", recursive=False, limit=100):
            if "reproduc" in f.name.lower():
                _add(f)
    for f in _collect_files(ws, pattern="*reproduc*.json", recursive=True, limit=100):
        _add(f)
    if arts.exists():
        for child in sorted(arts.iterdir()):
            if not child.is_dir() or child.name in _SKIP_TOP_DIRS:
                continue
            try:
                files = [p for p in child.iterdir() if p.is_file() and "reproduc" in p.name.lower() and p.suffix.lower() == ".json"]
            except OSError:
                continue
            for f in files[:30]:
                _add(f)

    if not records:
        return {
            "evidence_count": 0, "genuine_evidence_count": 0, "best": None,
            "records": [], "rejected": [], "status": "INCONCLUSIVE", "classification": None,
        }
    genuine_records = [r for r in records if r["genuine"]]
    rejected = [r for r in records if not r["genuine"]]

    def _mode_rank(rec: dict[str, Any]) -> int:
        m = str(rec.get("mode") or "").lower()
        if "full" in m:
            return 3
        if "cache" in m:
            return 2
        if "report" in m:
            return 1
        return 0

    if not genuine_records:
        presence = any(r["provenance"] == "presence_only" for r in rejected)
        return {
            "evidence_count": len(records),
            "genuine_evidence_count": 0,
            "best": None,
            "records": [],
            "rejected": rejected,
            "status": "UNVERIFIED",
            "classification": "PRESENCE_ONLY" if presence else "UNVERIFIED",
            "reason": (
                "only presence-only/unverified reproduction evidence found; a presence check is not a recomputation"
                if presence else "reproduction evidence files lack genuine engine/study provenance"
            ),
        }
    # Latest genuine evidence decides current status; ties prefer full > cache > report then class.
    genuine_records.sort(
        key=lambda r: (r["timestamp"], _mode_rank(r), _RANK.get(r["classification"], -99), str(r.get("path"))),
        reverse=True,
    )
    best = genuine_records[0]
    status = "PASS" if best["classification"] in GENUINE_PASS_CLASSES else "FAIL"
    history_failures = [
        {"path": r["path"], "mode": r["mode"], "classification": r["classification"], "recorded_at": r.get("recorded_at")}
        for r in genuine_records[1:]
        if r["classification"] not in GENUINE_PASS_CLASSES
    ]
    modes_latest: dict[str, dict[str, Any]] = {}
    for r in genuine_records:
        m = str(r.get("mode") or "unknown")
        if m not in modes_latest:
            modes_latest[m] = {"classification": r["classification"], "path": r["path"], "recorded_at": r.get("recorded_at")}
    return {
        "evidence_count": len(records),
        "genuine_evidence_count": len(genuine_records),
        "best": best,
        "records": genuine_records,
        "rejected": rejected,
        "status": status,
        "classification": best["classification"],
        "represents": "PASS" if status == "PASS" else "FAIL",
        "latest_by_mode": modes_latest,
        "history_failures": history_failures,
    }


def write_workspace_reproduction_record(store: Any, research_id: str, result: dict[str, Any]) -> Path | None:
    """Persist a genuine study-linked reproduction result under the research workspace.

    Presence-only results are never persisted as reproduction evidence.
    """
    if not isinstance(result, dict) or not result.get("classification"):
        return None
    cls = str(result.get("classification")).upper()
    mode = str(result.get("mode") or "").lower()
    if cls in PRESENCE_CLASSES or "presence" in mode or mode not in GENUINE_MODES:
        return None
    if not (isinstance(result.get("study_reproduce"), dict) or result.get("study_id")):
        return None
    try:
        from quantlab.lab.workspace import research_workspace_dir

        safe = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in str(result.get("mode") or "cache_verification"))[:60]
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        out_dir = research_workspace_dir(store, research_id) / "metrics"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"reproduce_{safe}_{stamp}.json"
        payload = {
            "schema": "quantlab.lab_reproduction_record.v1",
            "research_id": research_id,
            "source": "lab_study_reproduce",
            "study_linked": True,
            "provenance": {
                "generator": "quantlab.lab.experiment_tools.reproduce_experiment_record",
                "study_linked": True,
                "engine_verified": True,
            },
            "recorded_at": now_iso(),
            "mode": result.get("mode"),
            "classification": cls,
            "identical": bool(result.get("identical")),
            "reproduce": result,
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        tmp.replace(path)
        return path
    except Exception:  # noqa: BLE001
        return None


__all__ = [
    "GENUINE_MODES",
    "GENUINE_PASS_CLASSES",
    "PRESENCE_CLASSES",
    "discover_reproduction_evidence",
    "write_workspace_reproduction_record",
]
