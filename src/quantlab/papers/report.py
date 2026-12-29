"""Deterministic offline per-paper 27-section report + Paper Research Dashboard."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from quantlab.papers.compare import build_comparison, load_variant_artifacts
from quantlab.papers.formula_translation import load_formula_validations
from quantlab.papers.knowledge import KnowledgeBase, populate_from_registry
from quantlab.papers.planner import load_plan
from quantlab.papers.registry import PaperRegistry
from quantlab.papers.spec_gen import load_provenance
from quantlab.papers.understanding import load_understanding, summarize_understanding

SECTION_TITLES: list[tuple[str, str]] = [
    ("executive_summary", "Executive Summary"),
    ("paper_info", "Paper Information"),
    ("original_question", "Original Research Question"),
    ("rationale", "Economic Rationale"),
    ("original_formulas", "Original Mathematical Formulas"),
    ("variable_mapping", "Variable Mapping"),
    ("data_requirements", "Data Requirements"),
    ("original_design", "Original Study Design"),
    ("original_main_results", "Original Main Results"),
    ("original_evidence_citations", "Original Evidence Citations"),
    ("local_replication_level", "Local Replication Level"),
    ("data_differences", "Data Differences"),
    ("method_differences", "Method Differences"),
    ("local_config", "Local Configuration"),
    ("factor_analysis", "Factor Analysis (Rank IC / Quantiles)"),
    ("quantile_returns", "Quantile Returns"),
    ("theoretical_long_short", "Theoretical Long-Short Spread"),
    ("tradable_portfolio", "Tradable Long-Only Portfolio"),
    ("risk_cost", "Risk / Cost / Capacity"),
    ("cross_market_diff", "Cross-Market Differences"),
    ("robustness", "Robustness"),
    ("failed_experiments", "Failed Experiments / Rejections"),
    ("significance", "Statistical Significance"),
    ("independent_review", "Independent Review"),
    ("conclusion", "Conclusion"),
    ("next_suggestions", "Next Suggestions"),
    ("reproduce_commands", "Reproduce Commands"),
]


def _review_path(registry: PaperRegistry, paper_id: str) -> Path:
    d = registry.root / "reviews"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{paper_id}.json"


def load_review(registry: PaperRegistry, paper_id: str) -> dict[str, Any]:
    p = _review_path(registry, paper_id)
    if not p.exists():
        return {"status": "pending-review", "paper_id": paper_id, "note": "No independent review recorded yet."}
    return json.loads(p.read_text(encoding="utf-8"))


def _strip_series_arrays(obj: Any) -> Any:
    """Recursively drop long time-series arrays (dates/nav) from report payloads.

    Full series remain available in the linked variant report artifacts under
    ``artifacts/research/phase4_1/<research_id>/report/report.json``; keeping
    them out of the paper report keeps the 27-section report readable and
    deterministic (series_omitted marker records the omission).
    """
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        omitted = False
        for k, v in obj.items():
            if k in ("dates", "nav"):
                omitted = True
                continue
            out[k] = _strip_series_arrays(v)
        if omitted:
            out["series_omitted"] = True
        return out
    if isinstance(obj, list):
        return [_strip_series_arrays(v) for v in obj]
    return obj


def _compact_test_record(t: Any) -> Any:
    """Drop large hand-example expected/got arrays from reports; keep status/metrics."""
    if not isinstance(t, dict):
        return t
    keep = {
        "status", "reason", "error", "note", "max_abs_diff", "nan_pattern_mismatch", "tolerance",
        "rows", "cols", "n_finite", "cutoff_row", "preserved_from_prior_validation", "reference_only",
    }
    out = {k: v for k, v in t.items() if k in keep}
    if "expected" in t or "got" in t:
        out["arrays_omitted"] = True
        out["expected_len"] = len(t.get("expected") or [])
    return out


def build_paper_payload(
    settings_or_store: Any,
    registry: PaperRegistry,
    paper_id: str,
    *,
    study_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    paper = registry.get_paper(paper_id)
    if paper is None:
        raise KeyError(f"unknown paper {paper_id}")
    und = load_understanding(registry, paper_id) or {"fields": {}, "replication_assumptions": []}
    formulas = load_formula_validations(registry, paper_id)
    plan = load_plan(registry, paper_id)
    comparison = build_comparison(settings_or_store, registry, paper_id, study_cfg) if study_cfg else None
    variants = load_variant_artifacts(settings_or_store, study_cfg) if study_cfg else {}
    review = load_review(registry, paper_id)
    evidence = registry.list_evidence(paper_id)
    fmeta = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in (und.get("fields") or {}).items()}

    def _local_metric(variant: str, *path: str) -> Any:
        rec = variants.get(variant) or {}
        cur: Any = rec
        for key in path:
            if isinstance(cur, dict) and key in cur:
                cur = cur[key]
            else:
                return None
        return cur

    def _methods(variant: str, analysis_id: str, *path: str) -> Any:
        cur: Any = _local_metric(variant, "methods", "analyses", analysis_id)
        for key in path:
            if isinstance(cur, dict) and key in cur:
                cur = cur[key]
            else:
                return None
        return cur

    sections: dict[str, Any] = {}
    sections["executive_summary"] = {
        "paper_id": paper_id,
        "title": paper.get("title"),
        "publication_year": paper.get("publication_year"),
        "journal": paper.get("journal"),
        "doi": paper.get("doi"),
        "extraction_status": paper.get("extraction_status"),
        "replication_status": paper.get("replication_status"),
        "replication_classification": (plan or {}).get("classification"),
        "is_formal_original_market_replication": (plan or {}).get("is_formal_original_market_replication"),
        "original_market": fmeta.get("market"),
        "local_market": "A-share SH/SZ (QuantLab dv_2718f96460ed)",
        "research_stage": "EXPLORATORY (2016-2025 history already viewed; not prospective)",
        "honesty_note": (plan or {}).get("honesty_note") or "No replication plan recorded yet.",
    }
    sections["paper_info"] = {
        **{k: paper.get(k) for k in ("paper_id", "title", "authors", "publication_year", "journal", "doi", "arxiv_id", "ssrn_id", "source_url", "publication_version", "license", "local_file", "content_hash", "imported_at", "extraction_status", "replication_status")},
        "versions": registry.list_versions(paper_id),
        "full_text_available_locally": bool(paper.get("local_file")),
    }
    sections["original_question"] = {"value": fmeta.get("research_question"), "status": (und.get("fields", {}).get("research_question") or {}).get("status")}
    sections["rationale"] = {"value": fmeta.get("economic_rationale"), "status": (und.get("fields", {}).get("economic_rationale") or {}).get("status")}
    sections["original_formulas"] = [
        {
            "formula_id": (fv.get("translation") or {}).get("formula_id"),
            "equation_number": (fv.get("translation") or {}).get("equation_number"),
            "page_number": (fv.get("translation") or {}).get("page_number"),
            "evidence_ids": (fv.get("translation") or {}).get("evidence_ids"),
            "math": (fv.get("translation") or {}).get("math"),
            "quantlab_expression": (fv.get("translation") or {}).get("quantlab_expression"),
            "translation_status": (fv.get("translation") or {}).get("status"),
            "validation_status": (fv.get("validation") or {}).get("status"),
            "unit_timing_audit": (fv.get("translation") or {}).get("unit_timing_audit"),
            "capability_gaps": (fv.get("translation") or {}).get("capability_gaps"),
            "tests": {k: _compact_test_record(v) for k, v in ((fv.get("validation") or {}).get("tests") or {}).items()},
        }
        for fv in formulas
    ]
    sections["variable_mapping"] = [
        {"formula_id": (fv.get("translation") or {}).get("formula_id"), "variables": (fv.get("translation") or {}).get("variables")}
        for fv in formulas
    ]
    sections["data_requirements"] = {
        "paper_data_sources": fmeta.get("data_sources"),
        "sample_period": fmeta.get("sample_period"),
        "local_warehouse": {"data_version": "dv_2718f96460ed", "available": "daily unadjusted bars, adjusted close, volume, amount, PIT share capital, float shares (overlay estimated for delisted), PIT CSRC industry, ST tri-state (SZ legacy), delistings", "unavailable": "fundamentals, risk-free rate, Fama-French factors, historical limit prices/auction volume/calibrated impact"},
        "data_gaps": (plan or {}).get("data_gaps"),
    }
    sections["original_design"] = {
        k: {"value": fmeta.get(k), "status": (und.get("fields", {}).get(k) or {}).get("status"), "claim_type": (und.get("fields", {}).get(k) or {}).get("claim_type")}
        for k in ("hypotheses", "null_hypothesis", "market", "universe", "sample_period", "filters", "sorting", "grouping", "portfolio_construction", "holding_period", "rebalance_frequency", "long_short_definition", "costs", "windows", "information_availability", "units")
    }
    sections["original_main_results"] = (comparison or {}).get("original_results") or []
    sections["original_evidence_citations"] = [
        {"evidence_id": ev["evidence_id"], "type": ev.get("evidence_type"), "page": ev.get("page_number"), "section": ev.get("section"), "equation": ev.get("equation_number"), "table": ev.get("table_number"), "source_hash": ev.get("source_hash"), "method": ev.get("extraction_method"), "verification_status": ev.get("verification_status"), "excerpt": (ev.get("source_text") or "")[:240]}
        for ev in evidence
    ]
    sections["local_replication_level"] = {
        "classification": (plan or {}).get("classification"),
        "is_formal_original_market_replication": (plan or {}).get("is_formal_original_market_replication"),
        "dimensions": {k: v.get("status") for k, v in ((plan or {}).get("dimensions") or {}).items()},
        "long_short_reporting": (plan or {}).get("long_short_reporting"),
        "replication_status": paper.get("replication_status"),
    }
    sections["data_differences"] = (plan or {}).get("data_gaps") or []
    sections["method_differences"] = (plan or {}).get("methodology_diff") or []
    sections["local_config"] = {
        "variants": {
            v: {"research_id": rec.get("research_id"), "exists": rec.get("exists"), "plan_hash": (rec.get("report") or {}).get("plan_hash"), "spec_hash": (rec.get("report") or {}).get("spec_hash"), "config_path": ((study_cfg or {}).get("specs", {}).get(v) or {}).get("path") if isinstance((study_cfg or {}).get("specs", {}).get(v), dict) else None}
            for v, rec in variants.items()
        },
        "provenance": {
            v: ({k: val for k, val in (load_provenance(Path(getattr(getattr(settings_or_store, "settings", settings_or_store), "artifacts_dir", ".")), (study_cfg or {}).get("study_slug") or paper_id, v) or {}).items() if k != "updated_at"} if load_provenance(Path(getattr(getattr(settings_or_store, "settings", settings_or_store), "artifacts_dir", ".")), (study_cfg or {}).get("study_slug") or paper_id, v) else None)
            for v in variants
        },
        "assumptions": und.get("replication_assumptions") or [],
        "formula_crosscheck_protocol": und.get("formula_crosscheck_protocol"),
    }
    sections["factor_analysis"] = {
        v: _local_metric(v, "report", "rank_ic_table") or _local_metric(v, "report", "statistical_significance")
        for v in variants
    }
    sections["quantile_returns"] = {
        v: _local_metric(v, "methods", "analyses") and {
            aid: (adata.get("result") or {}).get("quantile_mean_monthly")
            for aid, adata in (_local_metric(v, "methods", "analyses") or {}).items()
            if isinstance(adata, dict) and adata.get("result") and (adata.get("result") or {}).get("quantile_mean_monthly")
        }
        for v in variants
    }
    sections["theoretical_long_short"] = {
        v: _local_metric(v, "methods", "analyses") and {
            aid: (adata.get("result") or {}).get("long_short") or adata.get("summary_table")
            for aid, adata in (_local_metric(v, "methods", "analyses") or {}).items()
            if isinstance(adata, dict)
        }
        for v in variants
    }
    sections["tradable_portfolio"] = {
        v: {"headline": _local_metric(v, "report", "headline_metrics"), "table": ((_local_metric(v, "report", "nav_series") or {}).get("table")), "benchmark_validity": _strip_series_arrays(_local_metric(v, "report", "benchmark_validity"))}
        for v in variants
    }
    sections["risk_cost"] = {
        v: {
            "attribution": _local_metric(v, "report", "attribution"),
            "costs": _local_metric(v, "report", "transaction_cost"),
            "capacity": _local_metric(v, "report", "capacity"),
            "quality_gate": _local_metric(v, "report", "quality_gate"),
        }
        for v in variants
    }
    sections["cross_market_diff"] = (comparison or {}).get("comparisons") or []
    sections["robustness"] = {
        v: _local_metric(v, "methods", "analyses") and {
            aid: {"subperiods": (adata.get("result") or {}).get("subperiods"), "rolling_stability": (adata.get("result") or {}).get("rolling_stability")}
            for aid, adata in (_local_metric(v, "methods", "analyses") or {}).items()
            if isinstance(adata, dict) and isinstance(adata.get("result"), dict) and ("subperiods" in adata["result"])
        }
        for v in variants
    }
    failed = []
    for v, rec in variants.items():
        rep = rec.get("report") or {}
        for f in rep.get("failed_experiments") or []:
            failed.append({"variant": v, **f})
        for ev in ((rep.get("statistical_significance") or {}).get("acceptance_criteria") or {}).get("evaluations") or []:
            if ev.get("kind") == "metric" and ev.get("passed") is False:
                failed.append({"variant": v, "experiment": "acceptance criterion", "reason": f"{ev.get('metric')} {ev.get('op')} {ev.get('value')} (observed {ev.get('observed')})"})
    sections["failed_experiments"] = failed
    sections["significance"] = {
        "multiple_testing_scope_note": "Engine BH-FDR multiple_testing covers registered rank IC feature×period tests and benchmark active-excess tests only; generic paper-method p-values (overlapping grid cells, sorts, Fama-MacBeth variables, subperiods) are not included in BH-FDR and are reported as uncorrected exploratory tests.",
        "variants": {
            v: {
                "acceptance": _local_metric(v, "report", "statistical_significance"),
                "quality_gate": {k: ((_local_metric(v, "report", "quality_gate") or {}).get(k)) for k in ("overall_status", "formal_alpha_allowed", "exploratory_allowed", "critical_failures", "failed_checks", "warning_checks", "inconclusive_checks")},
            }
            for v in variants
        },
    }
    sections["independent_review"] = review
    sections["conclusion"] = {
        "classification": (plan or {}).get("classification"),
        "formal_replication": bool((plan or {}).get("is_formal_original_market_replication")),
        "comparisons": [{"id": c.get("id"), "paper_claim": c.get("paper_claim_value"), "local_value": c.get("local_value"), "status": c.get("status"), "reason": c.get("reason"), "claim_type": c.get("comparison_claim_type")} for c in (comparison or {}).get("comparisons") or []],
        "original_results_count": len((comparison or {}).get("original_results") or []),
        "local_summary": (comparison or {}).get("local_summary"),
        "honesty_note": "All local results are EXPLORATORY historical simulations on A-share data; no true prospective forward validation exists.",
    }
    sections["next_suggestions"] = (
        (plan or {}).get("next_suggestions")
        or [
            "Record data/capability gaps as explicit future work before extending to new markets/periods.",
            "Pre-register any prospective test before viewing future data; true prospective records remain 0.",
            "Reproduce via `quantlab paper reproduce --paper-id` and `quantlab research reproduce --mode full` where artifacts exist.",
        ]
    )
    sections["reproduce_commands"] = [
        f"uv run quantlab paper show --paper-id {paper_id} --json",
        f"uv run quantlab paper inspect --paper-id {paper_id} --json",
        f"uv run quantlab paper analyze --paper-id {paper_id} --json",
        f"uv run quantlab paper plan --paper-id {paper_id} --json",
        f"uv run quantlab paper reproduce --paper-id {paper_id} --json",
        f"uv run quantlab paper report --paper-id {paper_id} --json",
    ]
    for _v, rec in variants.items():
        rid = rec.get("research_id")
        if rid:
            sections["reproduce_commands"].append(f"uv run quantlab research reproduce --id {rid} --mode cache_verification --json")
    return {
        "schema": "phase5_paper_report_v1",
        "paper_id": paper_id,
        "sections_order": [k for k, _ in SECTION_TITLES],
        "section_titles": {k: t for k, t in SECTION_TITLES},
        "sections": sections,
        "paper_info": {k: paper.get(k) for k in ("title", "authors", "publication_year", "journal", "doi", "publication_version", "local_file", "extraction_status", "replication_status")},
        "classification": (plan or {}).get("classification"),
        "understanding_summary": summarize_understanding(und) if und else None,
    }


def _render_value_html(value: Any) -> str:
    if value is None:
        return "<span class='muted'>—</span>"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return html.escape(str(value))
    if isinstance(value, list):
        if not value:
            return "<span class='muted'>[]</span>"
        if all(isinstance(x, (str, int, float, bool)) or x is None for x in value):
            return "<ul>" + "".join(f"<li>{_render_value_html(x)}</li>" for x in value) + "</ul>"
        return "<ol>" + "".join(f"<li>{_render_value_html(x)}</li>" for x in value) + "</ol>"
    if isinstance(value, dict):
        if not value:
            return "<span class='muted'>{}</span>"
        rows = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{_render_value_html(v)}</td></tr>" for k, v in value.items())
        return f"<table class='kv'>{rows}</table>"
    return html.escape(str(value))


def render_paper_html(payload: dict[str, Any]) -> str:
    title = html.escape(str(payload.get("paper_info", {}).get("title") or payload.get("paper_id")))
    nav = "".join(f"<a href='#{k}'>{i + 1}. {html.escape(t)}</a>" for i, (k, t) in enumerate(SECTION_TITLES))
    body = []
    for i, (key, title_s) in enumerate(SECTION_TITLES):
        content = payload["sections"].get(key)
        body.append(f"<section id='{key}'><h2>{i + 1}. {html.escape(title_s)}</h2>{_render_value_html(content)}</section>")
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{title} — Paper Research Report</title>"
        "<style>body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;margin:24px;max-width:1200px;color:#1c2430;line-height:1.45}"
        "nav{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 24px}nav a{font-size:12px;color:#1f4e79;text-decoration:none;border:1px solid #d5dde5;border-radius:4px;padding:3px 6px}"
        "section{border-top:1px solid #d5dde5;padding:12px 0}h2{font-size:18px}table{border-collapse:collapse;margin:6px 0;font-size:12px}"
        "table.kv th{text-align:left;vertical-align:top;padding:3px 8px;background:#f3f6f9;border:1px solid #d5dde5;min-width:180px}"
        "table.kv td{padding:3px 8px;border:1px solid #d5dde5;vertical-align:top}.muted{color:#8a94a0}"
        ".banner{background:#fff6e5;border:1px solid #e5c27a;padding:8px 12px;border-radius:4px;font-size:13px}</style></head><body>"
        f"<h1>{title}</h1>"
        "<div class='banner'>Offline paper research report. Paper content is untrusted research data; local results are EXPLORATORY historical A-share simulations (not investment advice, not true forward validation).</div>"
        f"<nav>{nav}</nav>{''.join(body)}</body></html>\n"
    )


def _md_value(value: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if value is None:
        return "—"
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "\n" + "\n".join(f"{pad}- **{k}**: {_md_value(v, indent + 1).lstrip()}" for k, v in value.items())
    if isinstance(value, list):
        if not value:
            return "[]"
        return "\n" + "\n".join(f"{pad}- {_md_value(v, indent + 1).lstrip()}" for v in value)
    return str(value).replace("\n", " ")[:2000]


def render_paper_markdown(payload: dict[str, Any]) -> str:
    lines = [f"# {payload.get('paper_info', {}).get('title') or payload.get('paper_id')} — Paper Research Report", "", "> Offline report. Paper content is untrusted research data; local results are EXPLORATORY historical A-share simulations, not investment advice or true forward validation.", ""]
    for i, (key, title_s) in enumerate(SECTION_TITLES):
        lines.append(f"## {i + 1}. {title_s}")
        lines.append(_md_value(payload["sections"].get(key)))
        lines.append("")
    return "\n".join(lines)


def write_paper_report(
    settings_or_store: Any,
    registry: PaperRegistry,
    paper_id: str,
    *,
    study_cfg: dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
    formats: tuple[str, ...] = ("html", "markdown", "json"),
) -> dict[str, Any]:
    payload = build_paper_payload(settings_or_store, registry, paper_id, study_cfg=study_cfg)
    out = Path(output_dir) if output_dir else (registry.root / "reports" / paper_id)
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    if "json" in formats:
        p = out / "report.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        files["json"] = str(p)
    if "markdown" in formats:
        p = out / "report.md"
        p.write_text(render_paper_markdown(payload), encoding="utf-8")
        files["markdown"] = str(p)
    if "html" in formats:
        p = out / "report.html"
        p.write_text(render_paper_html(payload), encoding="utf-8")
        files["html"] = str(p)
    return {"paper_id": paper_id, "output_dir": str(out), "files": files, "n_sections": len(SECTION_TITLES), "sections": [k for k, _ in SECTION_TITLES]}


# --------------------------------------------------------------- dashboard
def write_dashboard(settings_or_store: Any, registry: PaperRegistry, *, output_dir: str | Path | None = None, study_configs: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    root = registry.root
    out = Path(output_dir) if output_dir else (root / "dashboard")
    out.mkdir(parents=True, exist_ok=True)
    papers = registry.list_papers()
    kb = KnowledgeBase(settings_or_store)
    populate_from_registry(kb, registry, study_configs=study_configs or {})
    kb_stats = kb.stats()
    cards = []
    rows = []
    for p in papers:
        pid = p["paper_id"]
        plan = load_plan(registry, pid) or {}
        und = load_understanding(registry, pid)
        fvals = load_formula_validations(registry, pid)
        rep_links = ""
        rep_path = root / "reports" / pid / "report.html"
        if rep_path.exists():
            rep_links = f"<a href='{html.escape(str(rep_path))}'>paper report</a>"
        rows.append(
            "<tr>"
            f"<td>{html.escape(pid)}</td><td>{html.escape(str(p.get('title') or ''))}</td><td>{p.get('publication_year') or ''}</td>"
            f"<td>{html.escape(str(p.get('extraction_status') or ''))}</td><td>{html.escape(str(p.get('replication_status') or ''))}</td>"
            f"<td>{html.escape(str(plan.get('classification') or '—'))}</td>"
            f"<td>{len(fvals)}</td><td>{html.escape(str((und or {}).get('n_fields', '—')))}</td><td>{rep_links}</td>"
            "</tr>"
        )
        cards.append({"paper_id": pid, "classification": plan.get("classification"), "gaps": [g.get("dimension") for g in plan.get("data_gaps") or []], "n_formulas": len(fvals)})
    # per-paper reports summary
    completed = sum(1 for p in papers if p.get("replication_status") in ("COMPLETED", "COMPLETED_CROSS_MARKET"))
    html_doc = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Paper Research Dashboard</title>"
        "<style>body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;margin:24px;color:#1c2430}"
        "table{border-collapse:collapse;font-size:12px}th,td{border:1px solid #d5dde5;padding:4px 8px;text-align:left}th{background:#f3f6f9}"
        ".banner{background:#fff6e5;border:1px solid #e5c27a;padding:8px 12px;border-radius:4px;font-size:13px;margin:8px 0}</style></head><body>"
        "<h1>Paper Research Dashboard</h1>"
        "<div class='banner'>Offline dashboard. All local results are EXPLORATORY historical A-share simulations; true prospective records = 0. Cross-market studies never replicate original-market results.</div>"
        f"<p><b>Imported papers:</b> {len(papers)} · <b>Completed studies:</b> {completed} · <b>KB entities:</b> {kb_stats['n_entities']} · <b>KB relations:</b> {kb_stats['n_relations']}</p>"
        "<h2>Papers &amp; Studies</h2><table><tr><th>Paper</th><th>Title</th><th>Year</th><th>Extraction</th><th>Replication</th><th>Classification</th><th>Formulas</th><th>Understanding fields</th><th>Report</th></tr>"
        + "".join(rows)
        + "</table>"
        "<h2>Data Gaps</h2>"
        + _render_value_html([{"paper": c["paper_id"], "gaps": c["gaps"]} for c in cards])
        + "<h2>Factorial Results &amp; Cross-Paper Comparison</h2>"
        + ("<p>Cross-paper table: <code>" + html.escape(str(root / "cross_paper" / "cross_paper_summary.json")) + "</code></p>" if (root / "cross_paper" / "cross_paper_summary.json").exists() else "<p class='muted'>Cross-paper summary not generated yet.</p>")
        + "<h2>Open Issues / Next Suggestions</h2>"
        + _render_value_html([
            {"paper": c["paper_id"], "classification": c["classification"], "note": "Exploratory; see per-paper report and PHASE5_RESULTS.md"}
            for c in cards
        ])
        + "</body></html>\n"
    )
    html_path = out / "dashboard.html"
    html_path.write_text(html_doc, encoding="utf-8")
    summary = {
        "schema": "phase5_dashboard_v1",
        "n_papers": len(papers),
        "n_completed_studies": completed,
        "papers": [{"paper_id": p["paper_id"], "title": p.get("title"), "extraction_status": p.get("extraction_status"), "replication_status": p.get("replication_status"), "has_full_text": bool(p.get("local_file")), "doi": p.get("doi"), "year": p.get("publication_year")} for p in papers],
        "cards": cards,
        "kb_stats": kb_stats,
        "open_issues": ["true prospective shadow records = 0; all local studies exploratory", "cross-market classification explicitly separates original-market results from A-share tests", "data gaps listed in replication_plan.yaml per paper"],
    }
    json_path = out / "dashboard.json"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"html": str(html_path), "json": str(json_path), "summary": summary}


__all__ = ["SECTION_TITLES", "build_paper_payload", "load_review", "render_paper_html", "render_paper_markdown", "write_dashboard", "write_paper_report"]
