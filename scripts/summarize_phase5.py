"""Summarize Phase 5 paper research artifacts into docs-ready tables (no fabrication).

Reads registry/plans/formulas/understanding/studies/reports/comparisons under
QUANTLAB_ARTIFACTS_DIR/papers and prints or writes traceable summaries.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from quantlab.config import Settings
from quantlab.papers.registry import PaperRegistry


def _load(p: Path) -> Any:
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        try:
            return yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None


def summarize(settings: Settings, paper_ids: list[str] | None = None) -> dict[str, Any]:
    reg = PaperRegistry(settings)
    papers = reg.list_papers()
    if paper_ids:
        papers = [p for p in papers if p["paper_id"] in paper_ids]
    root = Path(settings.artifacts_dir) / "papers"
    out: dict[str, Any] = {"papers": {}, "n_papers": len(papers)}
    for p in papers:
        pid = p["paper_id"]
        d: dict[str, Any] = {
            "meta": {k: p.get(k) for k in ("title", "authors", "publication_year", "journal", "doi", "publication_version", "source_url", "license", "local_file", "extraction_status", "replication_status")},
            "n_evidence": len(reg.list_evidence(pid)),
            "evidence_types": {},
            "understanding": _load(root / "understanding" / f"{pid}.json"),
            "formulas": [_load(f) for f in sorted((root / "formulas" / pid).glob("*.json"))] if (root / "formulas" / pid).exists() else [],
            "plan": _load(root / "plans" / pid / "replication_plan.yaml"),
            "comparison": _load(root / "comparisons" / f"{pid}.json"),
            "report_files": {},
        }
        for ev in reg.list_evidence(pid):
            t = ev.get("evidence_type") or "text"
            d["evidence_types"][t] = d["evidence_types"].get(t, 0) + 1
        if d["understanding"]:
            d["understanding_summary"] = {
                "status_counts": {s: sum(1 for f in (d["understanding"].get("fields") or {}).values() if f.get("status") == s) for s in ("EXTRACTED", "VERIFIED", "AMBIGUOUS", "INFERRED", "MISSING", "CONFLICTING")},
                "n_assumptions": len(d["understanding"].get("replication_assumptions") or []),
            }
        # study artifacts
        studies = root / "studies"
        study: dict[str, Any] = {}
        if studies.exists():
            for sd in sorted(studies.iterdir()):
                if not sd.is_dir():
                    continue
                sr = _load(sd / "study_run.json")
                if isinstance(sr, dict) and sr.get("paper_id") == pid:
                    study["study_run_path"] = str(sd / "study_run.json")
                    study["replication_status"] = sr.get("replication_status")
                    study["runs"] = {}
                    for v, rr in (sr.get("steps", {}).get("runs") or {}).items():
                        rid = rr.get("research_id")
                        rep = _load(Path(settings.artifacts_dir) / "research" / "phase4_1" / str(rid) / "report" / "report.json") if rid else None
                        run_sum = _load(Path(settings.artifacts_dir) / "research" / "phase4_1" / str(rid) / "run_summary.json") if rid else None
                        mp = rr.get("methods_path")
                        methods = _load(Path(mp)) if mp else None
                        study["runs"][v] = {
                            "research_id": rid, "status": rr.get("status"), "plan_hash": rr.get("plan_hash"), "spec_hash": rr.get("spec_hash"),
                            "n_experiments": rr.get("n_experiments"), "elapsed_seconds": rr.get("elapsed_seconds"), "peak_memory_mb": rr.get("peak_memory_mb"),
                            "quality_gate": rr.get("quality_gate"),
                            "headline_metrics": (rep or {}).get("headline_metrics"),
                            "acceptance": ((rep or {}).get("statistical_significance") or {}).get("acceptance_criteria"),
                            "rank_ic_table": ((rep or {}).get("factor_analysis") or {}).get("rank_ic_table"),
                            "failed_experiments": (rep or {}).get("failed_experiments"),
                            "report_path": str(Path(settings.artifacts_dir) / "research" / "phase4_1" / str(rid) / "report" / "report.html") if rid else None,
                            "methods_path": mp,
                            "methods": methods,
                            "run_summary_status": (run_sum or {}).get("status") if run_sum else None,
                        }
                std = _load(sd / "methods_standardized.json")
                if isinstance(std, dict) and std.get("paper_id") == pid:
                    study["standardized_methods_path"] = str(sd / "methods_standardized.json")
                    study["standardized_analyses"] = {
                        k: (v.get("result") or {}).get("long_short") for k, v in (std.get("analyses") or {}).items() if isinstance(v, dict) and v.get("type") in ("univariate_sort", "overlapping_long_short") and isinstance(v.get("result"), dict)
                    }
        d["study"] = study
        rp = root / "reports" / pid / "report.html"
        if rp.exists():
            d["report_files"] = {"html": str(rp), "markdown": str(rp.with_suffix(".md")), "json": str(rp.with_suffix(".json"))}
        out["papers"][pid] = d
    cross = _load(root / "cross_paper" / "cross_paper_summary.json")
    out["cross_paper"] = cross
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper-id", action="append")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    import os

    settings = Settings(
        data_dir=Path(os.environ.get("QUANTLAB_DATA_DIR", "/Users/zhiyutian/quantlab/data")),
        artifacts_dir=Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "/Users/zhiyutian/quantlab/artifacts")),
    )
    res = summarize(settings, args.paper_id)
    text = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
