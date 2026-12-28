"""Generate Research Spec V2 YAML configs from a generic paper study config.

A paper study config (``configs/papers/<slug>.yaml``) carries paper metadata,
evidence-backed formulas and a ``specs`` mapping with the four required
variants: ``original_method``, ``cross_market``, ``tradable``, ``robustness``.
Each variant provides common Spec V2 sections (validated strictly by
``quantlab.engine.spec_v2``) plus optional ``spec`` wrapper; the generator
merges ``base_spec`` defaults, injects provenance metadata and writes YAML
files under the given output directory. No paper-specific Python code, no
research-id/DOI/title dispatch: configs are pure data.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from quantlab.engine.spec_v2 import validate_spec_v2

VARIANTS = ("original_method", "cross_market", "tradable", "robustness")


def load_paper_study(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("paper_id"):
        raise ValueError(f"paper study config {p} requires paper_id")
    if not isinstance(data.get("specs"), dict):
        raise ValueError(f"paper study config {p} requires a specs mapping")
    return data


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _provenance_for(study_cfg: dict[str, Any], variant: str, spec_raw: dict[str, Any]) -> dict[str, Any]:
    formulas = study_cfg.get("formulas") or []
    equations = []
    for f in formulas:
        equations.append({
            "formula_id": f.get("formula_id"),
            "equation_number": f.get("equation_number"),
            "page_number": f.get("page_number"),
            "evidence_ids": f.get("evidence_ids") or [],
            "quantlab_expression": f.get("quantlab_expression"),
        })
    feats = {k: (v.get("expr") if isinstance(v, dict) else v) for k, v in (spec_raw.get("spec", spec_raw).get("features") or {}).items()}
    return {
        "paper_id": study_cfg["paper_id"],
        "replication_id": study_cfg.get("replication_id"),
        "variant": variant,
        "equations": equations,
        "features": feats,
        "research_id": ((spec_raw.get("metadata") or {}).get("id")),
        "plan_hash": None,
        "spec_hash": None,
        "experiment_ids": [],
        "artifact_ids": {},
        "report_files": {},
        "generated_from": study_cfg.get("config_path"),
    }


def generate_specs(
    study_cfg: dict[str, Any],
    *,
    output_dir: str | Path,
    data_version: str | None = None,
    write: bool = True,
) -> list[dict[str, Any]]:
    """Validate + write the four Spec V2 variants and return metadata records."""
    out_dir = Path(output_dir)
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
    base = study_cfg.get("base_spec") or {}
    specs = study_cfg.get("specs") or {}
    results: list[dict[str, Any]] = []
    for variant in VARIANTS:
        if variant not in specs:
            raise ValueError(f"paper study {study_cfg.get('paper_id')} missing required spec variant {variant!r}")
        raw = _deep_merge(base, specs[variant] or {})
        if "spec" not in raw and "apiVersion" not in raw:
            # allow shorthand: bare spec body under `spec:` or direct sections
            raw = {"apiVersion": "quantlab/v2", "kind": "Research", **raw}
        spec = raw.get("spec") if isinstance(raw.get("spec"), dict) else None
        if spec is None:
            raise ValueError(f"spec variant {variant!r} must contain metadata + spec")
        if data_version:
            spec.setdefault("data", {})
            if not spec["data"].get("version"):
                spec["data"]["version"] = data_version
        md = raw.setdefault("metadata", {})
        md.setdefault("version", 1)
        md.setdefault("tags", [])
        if study_cfg["paper_id"] not in md["tags"]:
            md["tags"] = sorted(set([*md["tags"], f"paper:{study_cfg['paper_id']}", f"variant:{variant}"]))
        md["parent_research"] = study_cfg.get("replication_id")
        md.setdefault("created_at", dt.date.today().isoformat())
        spec.setdefault("reporting", {})
        prov = _provenance_for(study_cfg, variant, raw)
        note = f"Phase 5 paper study {study_cfg['paper_id']} variant={variant}; evidence equations={[e.get('formula_id') for e in prov['equations']]}; see docs/papers/."
        rep = spec.setdefault("reporting", {})
        rep["note"] = ((rep.get("note") + " | ") if rep.get("note") else "") + note
        validated = validate_spec_v2(raw)
        # deterministic hash of generated normalized spec
        blob = json.dumps(validated, sort_keys=True, separators=(",", ":"), default=str)
        prov["generated_spec_hash"] = hashlib.sha256(blob.encode()).hexdigest()[:16]
        prov["research_id"] = validated["metadata"]["id"]
        path = out_dir / f"{study_cfg.get('study_slug') or study_cfg['paper_id']}__{variant}.yaml"
        if write:
            path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
        prov["config_path"] = str(path)
        results.append({"variant": variant, "path": str(path), "research_id": validated["metadata"]["id"], "validation": "OK", "provenance": prov})
    return results


def update_provenance(artifact_root: Path, study_slug: str, variant: str, updates: dict[str, Any]) -> Path:
    """Record runtime provenance (plan/spec hashes, experiment/artifact/report ids).

    ``artifact_root`` is the artifacts directory (``<artifacts_dir>``); files live in
    ``<artifacts_dir>/papers/provenance/<study_slug>__<variant>.json``.
    """
    d = Path(artifact_root) / "papers" / "provenance"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{study_slug}__{variant}.json"
    cur: dict[str, Any] = {}
    if path.exists():
        cur = json.loads(path.read_text(encoding="utf-8"))
    cur.update(updates)
    cur["updated_at"] = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def load_provenance(artifact_root: Path, study_slug: str, variant: str) -> dict[str, Any] | None:
    path = Path(artifact_root) / "papers" / "provenance" / f"{study_slug}__{variant}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


__all__ = ["VARIANTS", "generate_specs", "load_paper_study", "load_provenance", "update_provenance"]
