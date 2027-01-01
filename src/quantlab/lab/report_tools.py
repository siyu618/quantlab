"""Report generation, inspection and export for lab/registered V2 studies.

Reuses the existing deterministic report generator; ``inspect`` returns a
compact summary instead of dumping the full multi-megabyte report JSON.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from quantlab.engine import registry as ereg
from quantlab.lab.workspace import research_workspace_dir

_LARGE_SECTIONS = {"nav_series", "rolling_sharpe", "excess_return", "yearly_returns"}
_DEFAULT_EXPORT_KEYS = (
    "research_id", "version", "title", "research_stage", "data_version", "plan_hash", "spec_hash",
    "headline_metrics", "executive_summary", "conclusion", "research_question", "hypotheses",
    "known_limitations", "failed_experiments", "quality_gate", "universe",
)


def report_dir(store: Any, research_id: str) -> Path:
    return Path(store.settings.artifacts_dir) / "research" / "phase4_1" / research_id / "report"


def _load_report(store: Any, research_id: str) -> tuple[dict[str, Any], Path]:
    p = report_dir(store, research_id) / "report.json"
    if not p.exists():
        raise FileNotFoundError(
            f"report.json not found for {research_id!r} under {p.parent}; run `quantlab lab backtest run` or `quantlab research run` first"
        )
    return json.loads(p.read_text(encoding="utf-8")), p


def generate_report(store: Any, research_id: str, *, output: str | Path | None = None) -> dict[str, Any]:
    rec = ereg.get_spec_record(store, research_id)
    if rec is None:
        raise KeyError(f"study {research_id!r} is not registered in the V2 engine registry")
    res = ereg.regenerate_report(store, research_id)
    artifacts = dict(res.get("artifacts") or {})
    data_version = rec.get("data_version")
    output_format = None
    if output is not None:
        outp = Path(output)
        suffix = outp.suffix.lower()
        if suffix in (".html", ".htm", ""):
            output_format = "html"
            key = "html"
        elif suffix in (".md", ".markdown"):
            output_format = "markdown"
            key = "markdown"
        elif suffix == ".json":
            output_format = "json"
            key = "json"
        else:
            raise ValueError(f"unsupported --output extension {suffix!r}; use .html, .md or .json")
        src = artifacts.get(key)
        if not src or not Path(src).exists():
            raise FileNotFoundError(f"report {key} artifact not found after regeneration")
        outp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, outp)
        artifacts["output_copy"] = str(outp)
        artifacts["output_format"] = output_format
    return {
        "research_id": research_id,
        "status": "ok",
        "n_sections": res.get("n_sections"),
        "data_version": data_version,
        "output_format": output_format,
        "artifacts": artifacts,
    }


def inspect_report(
    store: Any, research_id: str, *, section: str | None = None
) -> dict[str, Any]:
    rep, path = _load_report(store, research_id)
    if section:
        if section in _LARGE_SECTIONS:
            raise ValueError(
                f"section {section!r} is large; use `quantlab lab report export --id {research_id} --format json --full`"
            )
        if section not in rep:
            raise KeyError(f"section {section!r} not found; available: {sorted(rep.keys())}")
        return {"research_id": research_id, "section": section, "value": rep.get(section), "data_version": rep.get("data_version"), "research_stage": rep.get("research_stage"), "report_json": str(path)}
    qg = rep.get("quality_gate") or {}
    ss = rep.get("statistical_significance") or {}
    acceptance = ss.get("acceptance_criteria") or {}
    out = {
        "research_id": rep.get("research_id") or research_id,
        "title": rep.get("title"),
        "version": rep.get("version"),
        "research_stage": rep.get("research_stage"),
        "data_version": rep.get("data_version"),
        "plan_hash": rep.get("plan_hash"),
        "spec_hash": rep.get("spec_hash"),
        "headline_metrics": rep.get("headline_metrics"),
        "executive_summary": rep.get("executive_summary"),
        "conclusion": rep.get("conclusion"),
        "research_question": rep.get("research_question"),
        "hypotheses": rep.get("hypotheses"),
        "known_limitations": rep.get("known_limitations"),
        "failed_experiments": rep.get("failed_experiments") or [],
        "quality_gate": {
            "status": qg.get("status") or qg.get("overall_status"),
            "formal_alpha_allowed": qg.get("formal_alpha_allowed"),
            "exploratory_allowed": qg.get("exploratory_allowed"),
            "checks": [
                {"check_id": c.get("check_id"), "status": c.get("status"), "critical": c.get("critical"), "reason": c.get("reason")}
                for c in (qg.get("checks") or [])
            ],
        },
        "acceptance": {
            "status": acceptance.get("status"),
            "n_metric_passed": acceptance.get("n_metric_passed"),
            "n_metric_failed": acceptance.get("n_metric_failed"),
            "evaluations": acceptance.get("evaluations") or [],
        },
        "multiple_testing": ss.get("multiple_testing"),
        "sections": sorted(rep.keys()),
        "artifacts": {
            "report_json": str(path),
            "report_markdown": str(path.parent / "report.md"),
            "report_html": str(path.parent / "report.html"),
        },
        "note": "Full report JSON is large; use --section or `lab report export` instead of dumping it.",
    }
    return out


def export_report(
    store: Any,
    research_id: str,
    *,
    fmt: str = "markdown",
    output: str | Path | None = None,
    full: bool = False,
) -> dict[str, Any]:
    fmt = str(fmt).lower()
    if fmt not in ("markdown", "html", "json", "all"):
        raise ValueError("fmt must be markdown | html | json | all")
    rep, rep_path = _load_report(store, research_id)
    out_dir = Path(output) if output and Path(output).suffix == "" else None
    if output is not None and out_dir is None:
        out_path = Path(output)
        out_dir = out_path.parent
        name_override = out_path.name
    else:
        name_override = None
        out_dir = out_dir or (research_workspace_dir(store, research_id) / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    produced: dict[str, str] = {}
    formats = ["markdown", "html", "json"] if fmt == "all" else [fmt]
    for f in formats:
        if f == "markdown":
            dest = out_dir / (name_override if (name_override and len(formats) == 1) else "report.md")
            src = rep_path.parent / "report.md"
            if not src.exists():
                ereg.regenerate_report(store, research_id)
            shutil.copy2(src, dest)
            produced["markdown"] = str(dest)
        elif f == "html":
            dest = out_dir / (name_override if (name_override and len(formats) == 1) else "report.html")
            src = rep_path.parent / "report.html"
            if not src.exists():
                ereg.regenerate_report(store, research_id)
            shutil.copy2(src, dest)
            produced["html"] = str(dest)
        else:
            dest = out_dir / (name_override if (name_override and len(formats) == 1) else ("report.full.json" if full else "report.summary.json"))
            payload = rep if full else {k: rep.get(k) for k in _DEFAULT_EXPORT_KEYS if k in rep}
            if not full:
                payload["warnings"] = [
                    "compact summary export; use --full for the complete report JSON (may be multi-megabyte)"
                ]
            dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
            produced["json"] = str(dest)
    return {
        "research_id": research_id, "formats": formats, "full_json": bool(full),
        "data_version": rep.get("data_version"), "artifacts": produced,
    }


__all__ = ["export_report", "generate_report", "inspect_report", "report_dir"]
