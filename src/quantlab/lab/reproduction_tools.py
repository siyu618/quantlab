"""Discovery and ingestion of reproduction evidence for lab quality checks.

Evidence sources (read-only):
* canonical engine records written by ``reproduce_research`` under
  ``artifacts/research/phase4_1/reproductions/<research_id>/reproduce_*.json``;
* lab workspace reproduction records under
  ``artifacts/research/<research_id>/metrics/reproduce*.json`` (and any
  ``*reproduc*.json`` under the workspace);
* optional legacy/CLI stdout JSON files under shallow artifact directories
  whose filename contains ``reproduc`` and whose content matches research_id;
* explicit paths passed by the caller.

No evidence is invented; absent evidence returns ``INCONCLUSIVE``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_RANK = {
    "IDENTICAL": 5,
    "NUMERICALLY_EQUIVALENT": 4,
    "DIFFERENT": 2,
    "MISSING_ARTIFACT": 1,
    "INVALID": 0,
    "FAILED": -1,
}

_SKIP_TOP_DIRS = {
    "research", "paper", "forward", "backups", "deployments", "papers", "web_agent",
    "models", "models_pre_review_v1", "jobs", "logs", "web", "data_reports",
}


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
    # Accept files under the study-specific directories even when research_id is omitted.
    p_str = str(path)
    if research_id and str(research_id) != expected_research_id:
        return None
    if not research_id and expected_research_id not in p_str:
        return None
    mode = repro.get("mode") or payload.get("mode")
    if not mode:
        mode = "report_regeneration" if "report" in path.name else ("full" if "full" in path.name else ("cache_verification" if "cache" in path.name else None))
    return {
        "path": str(path),
        "research_id": research_id or expected_research_id,
        "classification": str(classification).upper(),
        "identical": bool(repro.get("identical")),
        "mode": mode,
        "elapsed_seconds": repro.get("elapsed_seconds"),
        "nodes_computed": repro.get("nodes_computed"),
        "nodes_cached": repro.get("nodes_cached"),
        "diffs": repro.get("diffs") or [],
        "numeric_diffs": repro.get("numeric_diffs") or [],
        "reason": repro.get("reason"),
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
    """Collect reproduction records for ``research_id`` and rank the best evidence."""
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

    # 1. explicit evidence paths
    for extra in extra_paths or []:
        p = Path(extra)
        if p.is_dir():
            for f in _collect_files(p, pattern="*.json", recursive=True, limit=100):
                _add(f)
        else:
            _add(p)
    # 2. canonical engine reproduction records
    canon_root = arts / "research" / "phase4_1" / "reproductions" / research_id
    for f in _collect_files(canon_root, pattern="reproduce*.json", recursive=True, limit=100):
        _add(f)
    # 3. lab workspace metrics / logs
    ws = arts / "research" / research_id
    for sub in ("metrics", "logs", "reports"):
        for f in _collect_files(ws / sub, pattern="*.json", recursive=False, limit=100):
            if "reproduc" in f.name.lower():
                _add(f)
    for f in _collect_files(ws, pattern="*reproduc*.json", recursive=True, limit=100):
        _add(f)
    # 4. shallow non-research artifact dirs (CLI stdout saved by an agent), e.g. artifacts/tmp_x/reproduce_*.json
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
        return {"evidence_count": 0, "best": None, "records": [], "status": "INCONCLUSIVE"}
    record_class = {"IDENTICAL", "NUMERICALLY_EQUIVALENT"}

    def _mode_rank(rec: dict[str, Any]) -> int:
        m = str(rec.get("mode") or "").lower()
        if "full" in m:
            return 3
        if "cache" in m:
            return 2
        if "report" in m:
            return 1
        return 0

    failures = [r for r in records if r["classification"] not in record_class]
    if failures:
        # any failing reproduction evidence dominates; surface the weakest class
        failures.sort(key=lambda r: (_RANK.get(r["classification"], -99), _mode_rank(r), str(r.get("path"))))
        best = failures[0]
        status = "FAIL"
    else:
        # prefer independent uncached full recompute when available, then cache evidence
        records.sort(key=lambda r: (_mode_rank(r), _RANK.get(r["classification"], -99), str(r.get("path"))), reverse=True)
        best = records[0]
        status = "PASS"
    return {
        "evidence_count": len(records),
        "best": best,
        "records": records,
        "status": status,
        "classification": best["classification"],
        "represents": "PASS" if status == "PASS" else "FAIL",
    }


def write_workspace_reproduction_record(store: Any, research_id: str, result: dict[str, Any]) -> Path | None:
    """Persist a lab reproduction result under the research workspace (immutable filename per mode)."""
    if not isinstance(result, dict) or not result.get("classification"):
        return None
    try:
        from quantlab.lab.workspace import research_workspace_dir

        mode = str(result.get("mode") or "cache_verification")
        safe = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in mode)[:60]
        out_dir = research_workspace_dir(store, research_id) / "metrics"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"reproduce_{safe}.json"
        payload = {
            "schema": "quantlab.lab_reproduction_record.v1",
            "research_id": research_id,
            "mode": result.get("mode"),
            "classification": result.get("classification"),
            "identical": bool(result.get("identical")),
            "recorded_at": result.get("recorded_at"),
            "reproduce": result,
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        tmp.replace(path)
        return path
    except Exception:  # noqa: BLE001
        return None


__all__ = [
    "discover_reproduction_evidence",
    "write_workspace_reproduction_record",
]
