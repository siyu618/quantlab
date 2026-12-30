"""Papers & replication service (read-only registry/knowledge/artifacts).

Original paper results and QuantLab A-share cross-market results are displayed
separately and never conflated.  PDF access is by controlled document ID only
(paper_id looked up in the registry; the stored relative file must resolve
inside artifacts/papers/files); no arbitrary path parameter exists.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.web.serializers.common import (
    envelope,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import ro_connection

SOURCE = "papers/registry.sqlite + papers/knowledge.sqlite + papers/{understanding,formulas,comparisons} (read-only)"

PAPER_STUDY_PREFIX = {
    "jegadeesh_titman_1993": "paper_001_jt1993",
    "amihud_2002": "paper_002_amihud",
    "amihud_2019_revisit": "paper_002_amihud",
    "ang_hodrick_xing_zhang_2006": "paper_003_ang",
    "jegadeesh_1990": "paper_004_jg1990",
    "bali_cakici_whitelaw_2011": "paper_005_max",
}

UNDERSTANDING_SECTIONS = [
    ("universe", "Universe / 股票池"), ("sample_period", "Sample period / 样本期"), ("market", "Market / 市场"),
    ("data_sources", "Data sources / 数据来源"), ("sorting", "Sorting / 排序"), ("grouping", "Grouping / 分组"),
    ("holding_period", "Holding period / 持有期"), ("rebalance_frequency", "Rebalance / 调仓频率"),
    ("portfolio_construction", "Portfolio construction / 组合构建"), ("long_short_definition", "Long-short / 多空定义"),
    ("filters", "Filters / 过滤条件"), ("windows", "Windows / 参数窗口"), ("costs", "Costs / 交易成本"),
    ("statistical_tests", "Statistical tests / 统计检验"), ("risk_adjustment", "Risk adjustment / 风险调整"),
    ("regression", "Regression / 回归"), ("robustness", "Robustness / 稳健性"), ("units", "Units / 单位"),
]


def _json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _load_registry(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_papers(ctx)

    def loader() -> dict[str, Any]:
        out: dict[str, Any] = {"available": False, "papers": [], "versions": [], "evidence": [], "entities": [], "relations": [], "knowledge_available": False}
        reg = ctx.artifacts_dir / "papers" / "registry.sqlite"
        if reg.exists():
            try:
                with ro_connection(reg, snapshot=True) as con:
                    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "papers" in tables:
                        out["papers"] = [dict(r) for r in con.execute("SELECT * FROM papers ORDER BY paper_id").fetchall()]
                    if "paper_versions" in tables:
                        out["versions"] = [dict(r) for r in con.execute("SELECT * FROM paper_versions ORDER BY paper_id, imported_at").fetchall()]
                    if "evidence" in tables:
                        out["evidence"] = [dict(r) for r in con.execute("SELECT * FROM evidence ORDER BY paper_id, COALESCE(page_number, 999999), evidence_id").fetchall()]
                    out["available"] = bool(out["papers"])
            except Exception as exc:  # noqa: BLE001
                out["error"] = f"{type(exc).__name__}: {exc}"
        kn = ctx.artifacts_dir / "papers" / "knowledge.sqlite"
        if kn.exists():
            try:
                with ro_connection(kn, snapshot=True) as con:
                    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "entities" in tables:
                        out["entities"] = [dict(r) for r in con.execute("SELECT * FROM entities").fetchall()]
                    if "relations" in tables:
                        out["relations"] = [dict(r) for r in con.execute("SELECT * FROM relations").fetchall()]
                    out["knowledge_available"] = True
            except Exception:  # noqa: BLE001
                pass
        return out

    return ctx.cached("papers_registry", {}, loader, ttl=120.0)


def _contained_child(base: Path, *parts: str) -> Path | None:
    """Resolve ``base/parts...`` and require it to stay strictly under ``base`` (no traversal/symlink escape)."""
    for part in parts:
        if not isinstance(part, str) or part in ("", ".", "..") or "/" in part or "\\" in part or "\x00" in part:
            return None
    try:
        base_r = base.resolve()
        cand = (base / Path(*parts)).resolve()
        cand.relative_to(base_r)
    except (OSError, ValueError):
        return None
    return cand


def _comparison(ctx: Any, paper_id: str) -> dict[str, Any] | None:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo
        return demo.demo_paper_comparison(paper_id)
    base = ctx.artifacts_dir / "papers" / "comparisons"
    p = _contained_child(base, f"{paper_id}.json")
    return _json_file(p) if p is not None and p.is_file() else None


def _understanding(ctx: Any, paper_id: str) -> dict[str, Any] | None:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo
        return demo.demo_paper_understanding(paper_id)
    base = ctx.artifacts_dir / "papers" / "understanding"
    p = _contained_child(base, f"{paper_id}.json")
    return _json_file(p) if p is not None and p.is_file() else None


def _formulas(ctx: Any, paper_id: str) -> list[dict[str, Any]]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo
        return demo.demo_paper_formulas(paper_id)
    d = _contained_child(ctx.artifacts_dir / "papers" / "formulas", paper_id)
    if d is None or not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        if _contained_child(d, p.name) is None:
            continue
        obj = _json_file(p)
        if not isinstance(obj, dict):
            continue
        tr = obj.get("translation") or {}
        out.append({
            "formula_id": tr.get("formula_id") or p.stem,
            "math": sanitize_text(tr.get("math"), max_len=1500),
            "quantlab_expression": sanitize_text(tr.get("quantlab_expression") or tr.get("canonical_expression"), max_len=1500),
            "canonical_expression": tr.get("canonical_expression"),
            "status": tr.get("status"),
            "page_number": tr.get("page_number"),
            "equation_number": tr.get("equation_number"),
            "table_number": tr.get("table_number"),
            "assumptions": sanitize_deep(tr.get("assumptions") or []),
            "capability_gaps": sanitize_deep(tr.get("capability_gaps") or []),
            "transformations": sanitize_deep(tr.get("transformations") or []),
            "timing_notes": sanitize_text(tr.get("timing_notes"), max_len=500),
            "units_notes": sanitize_text(tr.get("units_notes"), max_len=500),
            "operators": sanitize_deep(tr.get("operators") or []),
            "variables": sanitize_deep(tr.get("variables") or []),
            "evidence_ids": tr.get("evidence_ids") or [],
            "expression_hash": tr.get("expression_hash"),
            "validation": sanitize_deep(obj.get("validation")),
        })
    return out


def _field_value(fields: dict[str, Any], key: str) -> dict[str, Any] | None:
    f = fields.get(key)
    if not isinstance(f, dict):
        return None
    return {
        "label": f.get("label"),
        "value": sanitize_text(f.get("value"), max_len=3000),
        "status": f.get("status"),
        "claim_type": f.get("claim_type"),
        "notes": sanitize_text(f.get("notes"), max_len=800),
        "evidence_ids": f.get("evidence_ids") or [],
    }


def _linked_studies(ctx: Any, paper_id: str) -> list[str]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo
        return demo.demo_paper_linked_studies(ctx, paper_id)
    prefix = PAPER_STUDY_PREFIX.get(paper_id)
    if not prefix:
        return []
    eng = ctx.artifacts_dir / "research" / "phase4_1" / "engine.sqlite"
    if not eng.exists():
        return []
    try:
        with ro_connection(eng, snapshot=True) as con:
            rows = con.execute("SELECT DISTINCT research_id FROM research_versions WHERE research_id LIKE ? ORDER BY research_id", (prefix + "%",)).fetchall()
            return [str(r[0]) for r in rows]
    except Exception:  # noqa: BLE001
        return []


def _paper_summary(p: dict[str, Any], reg: dict[str, Any], ctx: Any) -> dict[str, Any]:
    pid = str(p["paper_id"])
    evs = [e for e in reg.get("evidence", []) if str(e.get("paper_id")) == pid]
    vers = [v for v in reg.get("versions", []) if str(v.get("paper_id")) == pid]
    comp = _comparison(ctx, pid)
    comps = (comp or {}).get("comparisons") or []
    status_counts: dict[str, int] = {}
    for c in comps:
        s = str(c.get("status") or "UNKNOWN")
        status_counts[s] = status_counts.get(s, 0) + 1
    doc_available = _resolve_document_path(ctx, p.get("local_file")) is not None
    pages = sorted({int(e["page_number"]) for e in evs if e.get("page_number") is not None})
    return {
        "paper_id": pid,
        "title": sanitize_text(p.get("title"), max_len=400),
        "authors": sanitize_deep(_safe_list(p.get("authors_json"))),
        "publication_year": p.get("publication_year"),
        "journal": sanitize_text(p.get("journal"), max_len=250),
        "doi": p.get("doi"),
        "arxiv_id": p.get("arxiv_id"),
        "ssrn_id": p.get("ssrn_id"),
        "source_url": p.get("source_url"),
        "publication_version": p.get("publication_version"),
        "asset_class": p.get("asset_class"),
        "market": p.get("market"),
        "sample_period": p.get("sample_period"),
        "data_sources": sanitize_deep(_safe_list(p.get("data_sources_json"))),
        "keywords": sanitize_deep(_safe_list(p.get("keywords_json"))),
        "research_topics": sanitize_deep(_safe_list(p.get("research_topics_json"))),
        "license": sanitize_text(p.get("license"), max_len=400),
        "extraction_status": p.get("extraction_status"),
        "replication_status": p.get("replication_status"),
        "content_hash": p.get("content_hash"),
        "imported_at": p.get("imported_at"),
        "document_available": doc_available,
        "document_url": f"/api/v1/papers/{pid}/document" if doc_available else None,
        "evidence_count": len(evs),
        "evidence_pages": pages,
        "versions_count": len(vers),
        "has_understanding": _understanding(ctx, pid) is not None,
        "has_comparison": comp is not None,
        "n_comparisons": len(comps),
        "comparison_statuses": status_counts,
        "linked_studies": _linked_studies(ctx, pid),
        "layer": "ORIGINAL_PAPER + QUANTLAB_CROSS_MARKET_EXPLORATORY",
        "note": "Original paper results (US/original market) and QuantLab A-share cross-market results are reported separately; cross-market tests are not original replication.",
    }


def _safe_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except Exception:  # noqa: BLE001
            return []
    return []


def list_papers(ctx: Any, *, q: str | None = None, status: str | None = None, topic: str | None = None, sort: str = "paper_id", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    reg = _load_registry(ctx)
    items_all = [_paper_summary(p, reg, ctx) for p in reg.get("papers", [])]
    items = []
    for p in items_all:
        if status and p.get("replication_status") != status and p.get("extraction_status") != status:
            continue
        if topic and topic not in (p.get("research_topics") or []):
            continue
        if q:
            ql = q.lower()
            hay = f"{p['paper_id']} {p['title']} {' '.join(str(a) for a in p['authors'])} {p.get('journal') or ''} {p.get('market') or ''} {' '.join(str(t) for t in p['research_topics'])}".lower()
            if ql not in hay:
                continue
        items.append(p)
    try:
        items = sort_items(items, sort, {"paper_id": "paper_id", "title": "title", "publication_year": "publication_year", "replication_status": "replication_status"}, "paper_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": reg.get("available", False),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "status": status, "topic": topic},
        "sort": sort,
        "facets": {
            "replication_statuses": _counts([str(p.get("replication_status")) for p in items_all]),
            "extraction_statuses": _counts([str(p.get("extraction_status")) for p in items_all]),
            "topics": _counts([str(t) for p in items_all for t in (p.get("research_topics") or [])]),
        },
        "summary": {"n_papers": len(items_all), "n_documents": sum(1 for p in items_all if p["document_available"]), "n_evidence": sum(p["evidence_count"] for p in items_all)},
        "layer": "ORIGINAL_PAPER + CROSS_MARKET_EXPLORATORY",
    }, source=SOURCE)


def _counts(vals: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in vals:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def get_paper(ctx: Any, paper_id: str) -> dict[str, Any] | None:
    reg = _load_registry(ctx)
    p = next((x for x in reg.get("papers", []) if str(x.get("paper_id")) == paper_id), None)
    if p is None:
        return None
    summary = _paper_summary(p, reg, ctx)
    und = _understanding(ctx, paper_id) or {}
    fields = und.get("fields") or {}
    comp = _comparison(ctx, paper_id) or {}
    evs = [e for e in reg.get("evidence", []) if str(e.get("paper_id")) == paper_id]
    evidence_rows = [{
        "evidence_id": e.get("evidence_id"),
        "evidence_type": e.get("evidence_type"),
        "page_number": e.get("page_number"),
        "section": sanitize_text(e.get("section"), max_len=200),
        "equation_number": e.get("equation_number"),
        "table_number": e.get("table_number"),
        "source_text": sanitize_text(e.get("source_text"), max_len=1200),
        "source_hash": e.get("source_hash"),
        "extraction_method": e.get("extraction_method"),
        "confidence": e.get("confidence"),
        "verification_status": e.get("verification_status"),
        "note": sanitize_text(e.get("note"), max_len=400),
    } for e in evs]
    formulas = _formulas(ctx, paper_id)
    method_fields = []
    for key, label in UNDERSTANDING_SECTIONS:
        fv = _field_value(fields, key)
        if fv:
            fv["key"] = key
            fv["label"] = label
            method_fields.append(fv)
    missing_fields = [{"key": k, "label": (fields[k] or {}).get("label"), "status": (fields[k] or {}).get("status"), "notes": sanitize_text((fields[k] or {}).get("notes"), max_len=400)} for k in fields if isinstance(fields.get(k), dict) and fields[k].get("status") == "MISSING"]
    comparisons = []
    for c in comp.get("comparisons") or []:
        comparisons.append({
            "id": c.get("id"),
            "paper_claim_id": c.get("paper_claim_id"),
            "paper_claim_value": c.get("paper_claim_value"),
            "paper_claim_unit": c.get("paper_claim_unit"),
            "paper_claim_verified": c.get("paper_claim_verified"),
            "paper_evidence_ids": c.get("paper_evidence_ids") or [],
            "local_value": c.get("local_value"),
            "local_path": c.get("local_path"),
            "local_source": sanitize_text(c.get("local_source"), max_len=300),
            "status": c.get("status"),
            "reason": sanitize_text(c.get("reason"), max_len=500),
            "note": sanitize_text(c.get("note"), max_len=800),
            "comparison_claim_type": c.get("comparison_claim_type"),
            "local_claim_type": c.get("local_claim_type"),
        })
    local_summary = comp.get("local_summary") or {}
    local_headlines = []
    for kind, block in local_summary.items() if isinstance(local_summary, dict) else []:
        if isinstance(block, dict) and block.get("headline_metrics"):
            local_headlines.append({"study": kind, "acceptance": sanitize_deep(block.get("acceptance")), "headline_metrics": sanitize_deep(block.get("headline_metrics")), "exists": block.get("exists")})
    entities = [e for e in reg.get("entities", []) if str(e.get("paper_id")) == paper_id]
    ent_by_id = {str(e["entity_id"]): e for e in reg.get("entities", [])}
    entity_ids = {str(e["entity_id"]) for e in entities}
    rels = [r for r in reg.get("relations", []) if r.get("paper_id") == paper_id or str(r.get("src_id")) in entity_ids or str(r.get("dst_id")) in entity_ids]
    linked_entities = []
    for r in rels[:60]:
        src = ent_by_id.get(str(r.get("src_id"))) or {}
        dst = ent_by_id.get(str(r.get("dst_id"))) or {}
        linked_entities.append({
            "relation": r.get("rel"),
            "src": {"id": r.get("src_id"), "type": src.get("entity_type"), "name": sanitize_text(src.get("name"), max_len=200)},
            "dst": {"id": r.get("dst_id"), "type": dst.get("entity_type"), "name": sanitize_text(dst.get("name"), max_len=200)},
            "note": sanitize_text(r.get("note"), max_len=300),
        })
    sections = {
        "core_question": _field_value(fields, "research_question") or _field_value(fields, "hypotheses"),
        "null_hypothesis": _field_value(fields, "null_hypothesis"),
        "hypotheses": _field_value(fields, "hypotheses"),
        "economic_rationale": _field_value(fields, "economic_rationale"),
        "original_formulas": _field_value(fields, "original_formulas"),
        "math_formulas": formulas,
        "original_method": method_fields,
        "local_factor_expression": [
            {"formula_id": f["formula_id"], "quantlab_expression": f["quantlab_expression"], "status": f["status"], "assumptions": f["assumptions"], "capability_gaps": f["capability_gaps"], "timing_notes": f["timing_notes"]}
            for f in formulas
        ],
        "data_gaps": {
            "missing_fields": missing_fields,
            "capability_gaps": sanitize_deep([g for f in formulas for g in f.get("capability_gaps") or []]),
            "quantlab_caveats": [
                "ST status history partial: SZSE covered, SH/BJ unknown in historical PIT universe.",
                "Market-cap/industry PIT exposures unavailable; neutralisation not claimed.",
                "Float-share overlay for delisted SH/SZ is estimated (Tencent turnover-implied, never official).",
            ],
        },
        "original_results": {
            "original_main_results": _field_value(fields, "original_main_results"),
            "original_results_rows": sanitize_deep(comp.get("original_results") or []),
            "note": "As reported by the original paper in its original market/sample — not QuantLab results.",
        },
        "ashare_results": {
            "available": bool(local_headlines) or bool(comparisons),
            "label": "QuantLab A-share cross-market exploratory results (NOT original replication)",
            "headline_metrics": local_headlines,
            "comparisons": comparisons,
            "status_counts": _counts([str(c.get("status")) for c in comparisons]),
            "note": "Cross-market tests on A-share data (2016–2025 explored history) are exploratory and not a replication of original-market findings.",
        },
        "difference_analysis": {
            "comparisons": comparisons,
            "honesty_note": sanitize_text(comp.get("honesty_note"), max_len=1200),
            "claim_type_legend": sanitize_deep(comp.get("claim_type_legend") or {}),
            "understanding_summary": sanitize_deep(comp.get("understanding_summary") or und.get("n_fields") and {"n_fields": und.get("n_fields")}),
        },
        "evidence_pages": {
            "pages": sorted({int(e["page_number"]) for e in evs if e.get("page_number") is not None}),
            "items": evidence_rows,
            "n_evidence": len(evidence_rows),
        },
        "limitations": {
            "paper_limitations": _field_value(fields, "paper_limitations"),
            "replication_assumptions": sanitize_deep(und.get("replication_assumptions") or []),
            "honesty_note": sanitize_text(comp.get("honesty_note"), max_len=1200),
            "status_counts": (comp.get("understanding_summary") or {}).get("status_counts"),
        },
        "linked_studies": summary["linked_studies"],
        "linked_entities": linked_entities,
        "document": {"available": summary["document_available"], "url": summary["document_url"], "controlled_by_document_id_only": True, "note": "PDF served through /api/v1/papers/{document_id}/document only; no arbitrary path access."},
    }
    return envelope(ctx, {"available": True, "paper": summary, "sections": sections, "evidence": evidence_rows, "comparisons": comparisons, "formulas": formulas}, source=SOURCE, as_of=None)


def evidence(ctx: Any, paper_id: str, *, evidence_type: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any] | None:
    reg = _load_registry(ctx)
    if not any(str(p.get("paper_id")) == paper_id for p in reg.get("papers", [])):
        return None
    evs = [e for e in reg.get("evidence", []) if str(e.get("paper_id")) == paper_id]
    if evidence_type:
        evs = [e for e in evs if e.get("evidence_type") == evidence_type]
    items = [{
        "evidence_id": e.get("evidence_id"), "evidence_type": e.get("evidence_type"), "page_number": e.get("page_number"),
        "section": sanitize_text(e.get("section"), max_len=200), "equation_number": e.get("equation_number"),
        "table_number": e.get("table_number"), "source_text": sanitize_text(e.get("source_text"), max_len=1500),
        "verification_status": e.get("verification_status"), "confidence": e.get("confidence"),
        "extraction_method": e.get("extraction_method"), "note": sanitize_text(e.get("note"), max_len=400),
    } for e in evs]
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {"available": True, "paper_id": paper_id, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"evidence_type": evidence_type}}, source=SOURCE)


def _resolve_document_path(ctx: Any, local_file: Any) -> Path | None:
    """Containment-checked registry ``local_file`` -> PDF path inside artifacts/papers/files."""
    if not local_file:
        return None
    base = (ctx.artifacts_dir / "papers" / "files").resolve()
    try:
        candidate = (ctx.artifacts_dir / "papers" / str(local_file)).resolve()
        candidate.relative_to(base)
    except (OSError, ValueError):
        return None
    if candidate.suffix.lower() != ".pdf":
        return None
    return candidate if candidate.exists() and candidate.is_file() else None


def document_path(ctx: Any, document_id: str) -> Path | None:
    """Resolve a controlled document ID (paper_id) to a safe PDF path.

    Never accepts a filesystem path: looks up ``local_file`` in the registry and
    requires the resolved path to stay inside ``artifacts/papers/files``.
    """
    if not document_id or any(ch in document_id for ch in ("/", "\\", "..", "\x00")) or len(document_id) > 128:
        return None
    reg = _load_registry(ctx)
    p = next((x for x in reg.get("papers", []) if str(x.get("paper_id")) == document_id), None)
    if p is None:
        return None
    return _resolve_document_path(ctx, p.get("local_file"))


__all__ = ["SOURCE", "list_papers", "get_paper", "evidence", "document_path"]
