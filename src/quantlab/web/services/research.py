"""Research center service: studies, hypotheses, gaps, memory, review, trial ledger.

Read-only over ``research/phase4/research.sqlite`` (V1 agent studies, memory),
``research/phase4_1/engine.sqlite`` (V2 declarative engine studies) and
``research/phase6/phase6.sqlite`` (hypotheses, gaps, critic reviews, trial
ledger, budgets).  All results are EXPLORATORY (2016–2025 history viewed).
"""

from __future__ import annotations

import json
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import (
    envelope,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import ro_connection

SOURCE = "research/phase4 + phase4_1 + phase6 SQLite/artifacts (read-only, EXPLORATORY)"

PAPER_ID_BY_PREFIX = {
    "paper_001": "jegadeesh_titman_1993",
    "paper_002": "amihud_2002",
    "paper_003": "ang_hodrick_xing_zhang_2006",
    "paper_004": "jegadeesh_1990",
    "paper_005": "bali_cakici_whitelaw_2011",
}


def _j(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:  # noqa: BLE001
        return default


def _rows(path: Any, queries: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    if not path.exists():
        return {k: [] for k in queries}
    try:
        with ro_connection(path, snapshot=True) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for key, sql in queries.items():
                table = sql.split("FROM ", 1)[1].split()[0]
                out[key] = [dict(r) for r in con.execute(sql).fetchall()] if table in tables else []
    except Exception as exc:  # noqa: BLE001
        return {k: [] for k in queries} | {"_error": [{"error": f"{type(exc).__name__}: {exc}"}]}
    return out


def _load_phase6(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        return ctx.cached("research_phase6_demo", {}, lambda: __import__("quantlab.web.services.demo", fromlist=["x"]).demo_research_phase6(ctx), ttl=120.0)

    def loader() -> dict[str, Any]:
        path = ctx.artifacts_dir / "research" / "phase6" / "phase6.sqlite"
        data = _rows(path, {
            "hypotheses": "SELECT * FROM hypotheses ORDER BY hypothesis_id, version",
            "hypothesis_events": "SELECT * FROM hypothesis_events ORDER BY ts, id",
            "gaps": "SELECT * FROM gaps ORDER BY priority_score DESC, gap_id",
            "trial_families": "SELECT * FROM trial_families ORDER BY family_id",
            "trial_events": "SELECT * FROM trial_events ORDER BY ts DESC, event_id",
            "critic_reviews": "SELECT * FROM critic_reviews ORDER BY created_at DESC, review_id",
            "budgets": "SELECT * FROM budgets",
            "alphas": "SELECT alpha_id, version, status, payload_json FROM alphas ORDER BY alpha_id, version",
        })
        data["available"] = path.exists()
        data["path_present"] = path.exists()
        return data

    return ctx.cached("research_phase6", {}, loader, ttl=120.0)


def _load_phase4(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_research_phase4(ctx)

    def loader() -> dict[str, Any]:
        path = ctx.artifacts_dir / "research" / "phase4" / "research.sqlite"
        data = _rows(path, {
            "studies": "SELECT * FROM studies ORDER BY research_id",
            "runs": "SELECT * FROM runs ORDER BY started_at",
            "reviews": "SELECT * FROM reviews ORDER BY created_at DESC",
            "memory_items": "SELECT * FROM memory_items ORDER BY id",
            "memory_relations": "SELECT * FROM memory_relations ORDER BY id",
            "experiment_attempts": "SELECT * FROM experiment_attempts ORDER BY id",
            "workflow_steps": "SELECT run_id, step_name, status, duration_seconds, error FROM workflow_steps ORDER BY run_id, step_name",
        })
        data["available"] = path.exists()
        return data

    return ctx.cached("research_phase4", {}, loader, ttl=120.0)


def _load_engine(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_research_engine(ctx)

    def loader() -> dict[str, Any]:
        path = ctx.artifacts_dir / "research" / "phase4_1" / "engine.sqlite"
        data = _rows(path, {
            "research_versions": "SELECT * FROM research_versions ORDER BY research_id, version",
            "runs": "SELECT * FROM runs ORDER BY started_at",
        })
        data["available"] = path.exists()
        return data

    return ctx.cached("research_engine", {}, loader, ttl=120.0)


# ----------------------------------------------------------------- studies

def _summarize_engine_run(summary_json: Any) -> dict[str, Any]:
    s = _j(summary_json, {}) or {}
    acc = s.get("acceptance") or {}
    qg = s.get("quality_gate_summary") or {}
    rs = s.get("results_summary") or {}
    exps = []
    for _key, val in (rs.get("experiments") or {}).items():
        if not isinstance(val, dict):
            continue
        for name, exp in (val.items() if isinstance(val, dict) else []):
            if isinstance(exp, dict):
                m = exp.get("metrics") or {}
                exps.append({
                    "name": name,
                    "status": exp.get("status"),
                    "cumulative_return": clean_number(m.get("cumulative_return")),
                    "annualized_return": clean_number(m.get("annualized_return")),
                    "sharpe": clean_number(m.get("sharpe")),
                    "max_drawdown": clean_number(m.get("max_drawdown")),
                    "turnover": clean_number(m.get("turnover")),
                    "trade_count": m.get("trade_count"),
                })
    return {
        "acceptance_status": acc.get("status"),
        "n_metric_passed": acc.get("n_metric_passed"),
        "n_metric_failed": acc.get("n_metric_failed"),
        "n_rejection_triggered": acc.get("n_rejection_triggered"),
        "acceptance_evaluations": sanitize_deep((acc.get("evaluations") or [])[:20]),
        "rejection_evaluations": sanitize_deep((acc.get("rejection_evaluations") or [])[:20]),
        "quality_gate": {"overall_status": qg.get("overall_status"), "failed_checks": qg.get("failed_checks") or [], "warning_checks": qg.get("warning_checks") or [], "formal_alpha_allowed": qg.get("formal_alpha_allowed"), "exploratory_allowed": qg.get("exploratory_allowed")},
        "n_experiments": s.get("n_experiments"),
        "experiments": exps[:30],
        "ic": sanitize_deep(rs.get("ic") or {}),
        "multiple_testing": sanitize_deep(rs.get("multiple_testing") or {}),
        "data_version": s.get("data_version"),
        "plan_hash": s.get("plan_hash"),
        "spec_hash": s.get("spec_hash"),
    }


def _studies_list(ctx: Any) -> list[dict[str, Any]]:
    p6, p4, eng = _load_phase6(ctx), _load_phase4(ctx), _load_engine(ctx)
    studies: list[dict[str, Any]] = []
    # V2 engine studies (latest version per research_id)
    latest_ver: dict[str, dict[str, Any]] = {}
    ver_count: dict[str, int] = {}
    for r in eng.get("research_versions", []):
        rid = str(r["research_id"])
        latest_ver[rid] = r
        ver_count[rid] = ver_count.get(rid, 0) + 1
    runs_by: dict[str, list[dict[str, Any]]] = {}
    for r in eng.get("runs", []):
        runs_by.setdefault(str(r["research_id"]), []).append(r)
    for rid, rv in sorted(latest_ver.items()):
        runs = runs_by.get(rid, [])
        latest_run = sorted(runs, key=lambda x: str(x.get("started_at") or ""))[-1] if runs else None
        summ = _summarize_engine_run((latest_run or {}).get("summary_json")) if latest_run else {}
        spec = _j(rv.get("spec_json"), {}) or {}
        studies.append({
            "study_id": rid,
            "research_id": rid,
            "title": sanitize_text(rv.get("name") or rid, max_len=300),
            "status": rv.get("status"),
            "research_stage": rv.get("research_stage") or "EXPLORATORY",
            "origin": "V2_ENGINE" if not rid.startswith("phase6_") else "PHASE6_V2_ENGINE",
            "version": rv.get("version"),
            "versions_count": ver_count.get(rid, 1),
            "is_latest_version": True,
            "parent_version": rv.get("parent_version"),
            "change_reason": sanitize_text(rv.get("change_reason"), max_len=500),
            "data_version": rv.get("data_version"),
            "spec_hash": rv.get("spec_hash"),
            "plan_hash": rv.get("plan_hash"),
            "created_at": rv.get("created_at"),
            "updated_at": rv.get("updated_at"),
            "registered_at": rv.get("registered_at"),
            "n_runs": len(runs),
            "latest_run": {
                "run_id": (latest_run or {}).get("run_id"),
                "status": (latest_run or {}).get("status"),
                "started_at": (latest_run or {}).get("started_at"),
                "finished_at": (latest_run or {}).get("finished_at"),
                "elapsed_seconds": clean_number((latest_run or {}).get("elapsed_seconds")),
                "peak_memory_mb": clean_number((latest_run or {}).get("peak_memory_mb")),
                "error": sanitize_text((latest_run or {}).get("error"), max_len=500),
            } if latest_run else None,
            "acceptance_status": summ.get("acceptance_status"),
            "quality_gate_status": (summ.get("quality_gate") or {}).get("overall_status"),
            "n_experiments": summ.get("n_experiments"),
            "headline_experiments": summ.get("experiments", [])[:3],
            "study_type": spec.get("kind") if isinstance(spec, dict) else None,
            "layer": "EXPLORATORY",
            "report_available": rid == "example_low_volatility" or True,
            "linked_papers": [PID for prefix, PID in PAPER_ID_BY_PREFIX.items() if rid.startswith(prefix)],
            "linked_hypothesis": _hypothesis_id_for_study(rid, p6),
            "linked_alpha": _alpha_id_for_study(rid, p6),
        })
    # V1 agent studies
    for s in p4.get("studies", []):
        rid = str(s["research_id"])
        runs = [r for r in p4.get("runs", []) if str(r.get("research_id")) == rid]
        latest_run = sorted(runs, key=lambda x: str(x.get("started_at") or ""))[-1] if runs else None
        review = next((r for r in p4.get("reviews", []) if str(r.get("research_id")) == rid), None)
        studies.append({
            "study_id": rid,
            "research_id": rid,
            "title": sanitize_text(s.get("title") or rid, max_len=300),
            "status": s.get("status"),
            "research_stage": s.get("research_stage") or "EXPLORATORY",
            "origin": "V1_AGENT",
            "version": s.get("version"),
            "versions_count": 1,
            "is_latest_version": True,
            "parent_version": None,
            "change_reason": None,
            "data_version": s.get("data_version"),
            "spec_hash": s.get("current_plan_hash"),
            "plan_hash": s.get("current_plan_hash"),
            "created_at": s.get("created_at"),
            "updated_at": s.get("updated_at"),
            "registered_at": None,
            "n_runs": len(runs),
            "latest_run": {
                "run_id": (latest_run or {}).get("run_id"),
                "status": (latest_run or {}).get("status"),
                "started_at": (latest_run or {}).get("started_at"),
                "finished_at": (latest_run or {}).get("finished_at"),
                "elapsed_seconds": clean_number((latest_run or {}).get("elapsed_seconds")),
                "peak_memory_mb": clean_number((latest_run or {}).get("peak_memory_mb")),
                "error": sanitize_text((latest_run or {}).get("error"), max_len=500),
            } if latest_run else None,
            "acceptance_status": None,
            "quality_gate_status": None,
            "n_experiments": None,
            "headline_experiments": [],
            "study_type": "v1_agent_study",
            "layer": "EXPLORATORY",
            "report_available": True,
            "linked_papers": [],
            "linked_hypothesis": None,
            "linked_alpha": None,
            "review_verdict": review.get("verdict") if review else None,
            "n_failed_runs": sum(1 for r in runs if r.get("status") == "FAILED"),
            "n_completed_runs": sum(1 for r in runs if r.get("status") == "COMPLETED"),
        })
    return studies


def _hypothesis_id_for_study(rid: str, p6: dict[str, Any]) -> str | None:
    if not rid.startswith("phase6_"):
        return None
    suffix = rid[len("phase6_"):]
    hid = f"phase6_h_{suffix}"
    ids = {str(h["hypothesis_id"]) for h in p6.get("hypotheses", [])}
    return hid if hid in ids else None


def _alpha_id_for_study(rid: str, p6: dict[str, Any]) -> str | None:
    if not rid.startswith("phase6_"):
        return None
    aid = "alpha_" + rid
    ids = {str(a["alpha_id"]) for a in p6.get("alphas", [])}
    return aid if aid in ids else None


def list_studies(ctx: Any, *, q: str | None = None, status: str | None = None, origin: str | None = None, sort: str = "-updated_at", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    studies = _studies_list(ctx)
    items = []
    for s in studies:
        if status and str(s.get("status")) != status:
            continue
        if origin and s.get("origin") != origin:
            continue
        if q:
            ql = q.lower()
            hay = f"{s['study_id']} {s['title']} {s.get('origin')} {s.get('research_stage')}".lower()
            if ql not in hay:
                continue
        items.append(s)
    try:
        items = sort_items(items, sort, {"updated_at": "updated_at", "created_at": "created_at", "study_id": "study_id", "title": "title", "status": "status", "acceptance_status": "acceptance_status"}, "-updated_at")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "status": status, "origin": origin},
        "sort": sort,
        "facets": {"statuses": _counts([str(s.get("status")) for s in studies]), "origins": _counts([str(s.get("origin")) for s in studies]), "acceptance": _counts([str(s.get("acceptance_status")) for s in studies if s.get("acceptance_status")])},
        "layer": "EXPLORATORY",
    }, source=SOURCE)


def _counts(vals: list[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in vals:
        k = str(v)
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def get_study(ctx: Any, study_id: str) -> dict[str, Any] | None:
    studies = _studies_list(ctx)
    meta = next((s for s in studies if s["study_id"] == study_id), None)
    if meta is None:
        return None
    p4, eng, p6 = _load_phase4(ctx), _load_engine(ctx), _load_phase6(ctx)
    detail: dict[str, Any] = {"study": meta}
    if meta["origin"] in ("V2_ENGINE", "PHASE6_V2_ENGINE"):
        versions = [r for r in eng.get("research_versions", []) if str(r.get("research_id")) == study_id]
        runs = [r for r in eng.get("runs", []) if str(r.get("research_id")) == study_id]
        latest = versions[-1] if versions else {}
        spec = _j(latest.get("spec_json"), {}) or {}
        detail["spec"] = sanitize_deep(_strip_paths(spec))
        detail["versions"] = [
            {"version": v.get("version"), "status": v.get("status"), "spec_hash": v.get("spec_hash"), "plan_hash": v.get("plan_hash"), "data_version": v.get("data_version"), "created_at": v.get("created_at"), "updated_at": v.get("updated_at"), "change_reason": sanitize_text(v.get("change_reason"), max_len=300), "name": sanitize_text(v.get("name"), max_len=200)}
            for v in versions
        ]
        run_rows = []
        for r in runs:
            summ = _summarize_engine_run(r.get("summary_json"))
            run_rows.append({
                "run_id": r.get("run_id"), "version": r.get("version"), "status": r.get("status"),
                "started_at": r.get("started_at"), "finished_at": r.get("finished_at"),
                "elapsed_seconds": clean_number(r.get("elapsed_seconds")), "peak_memory_mb": clean_number(r.get("peak_memory_mb")),
                "error": sanitize_text(r.get("error"), max_len=500),
                "summary": summ,
            })
        detail["runs"] = sorted(run_rows, key=lambda x: str(x.get("started_at") or ""), reverse=True)[:20]
        latest_run = next((r for r in detail["runs"] if r["status"] == "COMPLETED"), detail["runs"][0] if detail["runs"] else None)
        detail["latest_results"] = (latest_run or {}).get("summary")
    elif meta["origin"] == "V1_AGENT":
        runs = [dict(r) for r in p4.get("runs", []) if str(r.get("research_id")) == study_id]
        detail["runs"] = [
            {"run_id": r.get("run_id"), "status": r.get("status"), "started_at": r.get("started_at"), "finished_at": r.get("finished_at"), "elapsed_seconds": clean_number(r.get("elapsed_seconds")), "peak_memory_mb": clean_number(r.get("peak_memory_mb")), "error": sanitize_text(r.get("error"), max_len=500), "data_version": r.get("data_version")}
            for r in sorted(runs, key=lambda x: str(x.get("started_at") or ""), reverse=True)
        ]
        rev = next((dict(r) for r in p4.get("reviews", []) if str(r.get("research_id")) == study_id), None)
        detail["review"] = sanitize_deep({"review_id": rev.get("review_id"), "verdict": rev.get("verdict"), "reviewer_role": rev.get("reviewer_role"), "status": rev.get("status"), "created_at": rev.get("created_at"), "payload": _j(rev.get("payload_json"), {})}) if rev else None
        attempts = [a for a in p4.get("experiment_attempts", []) if str(a.get("research_id")) == study_id]
        detail["attempts_summary"] = {"total": len(attempts), "statuses": _counts([str(a.get("status")) for a in attempts])}
    # relations / cross links
    maps = []
    for pid in meta.get("linked_papers") or []:
        maps.append({"type": "DERIVED_FROM", "target_type": "paper", "target_id": pid})
    if meta.get("linked_hypothesis"):
        maps.append({"type": "TESTS", "target_type": "hypothesis", "target_id": meta["linked_hypothesis"]})
    if meta.get("linked_alpha"):
        maps.append({"type": "PRODUCES", "target_type": "alpha", "target_id": meta["linked_alpha"]})
    detail["relations"] = maps
    detail["experiments"] = [{"experiment_id": r["run_id"], "status": r["status"], "elapsed_seconds": r.get("elapsed_seconds"), "finished_at": r.get("finished_at")} for r in (detail.get("runs") or [])[:20]]
    if meta.get("linked_hypothesis"):
        hyp = _hypothesis_detail_map(p6).get(meta["linked_hypothesis"])
        detail["hypothesis"] = {"hypothesis_id": hyp["hypothesis_id"], "title": hyp["title"], "status": hyp["status"]} if hyp else None
    return envelope(ctx, {"available": True, **detail}, source=SOURCE, as_of=meta.get("updated_at"))


def _strip_paths(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_paths(v) for k, v in obj.items() if k not in ("payload_path", "report_files", "run_summary_path", "log_path")}
    if isinstance(obj, list):
        return [_strip_paths(v) for v in obj]
    if isinstance(obj, str):
        return sanitize_text(obj, max_len=4000)
    return obj


# ------------------------------------------------------------- hypotheses

def _hypothesis_detail_map(p6: dict[str, Any]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for r in p6.get("hypotheses", []):
        hid = str(r["hypothesis_id"])
        prev = latest.get(hid)
        if prev is None or int(r.get("version") or 0) >= int(prev.get("version") or 0):
            latest[hid] = r
    events_by: dict[str, list[dict[str, Any]]] = {}
    for e in p6.get("hypothesis_events", []):
        events_by.setdefault(str(e.get("hypothesis_id")), []).append(e)
    critic_by: dict[str, list[dict[str, Any]]] = {}
    for c in p6.get("critic_reviews", []):
        key = str(c.get("hypothesis_id") or c.get("target_id"))
        critic_by.setdefault(key, []).append(c)
    out: dict[str, dict[str, Any]] = {}
    alpha_ids = {str(a["alpha_id"]): a for a in p6.get("alphas", [])}
    for hid, r in latest.items():
        payload = _j(r.get("payload_json"), {}) or {}
        suffix = hid[len("phase6_h_"):] if hid.startswith("phase6_h_") else hid
        study_id = f"phase6_{suffix}"
        alpha_id = f"alpha_phase6_{suffix}"
        status = str(r.get("status") or "DRAFT")
        factor_ids = []
        for fd in payload.get("factor_definitions") or []:
            if isinstance(fd, dict) and fd.get("name"):
                factor_ids.append(str(fd["name"]))
        relations = []
        if r.get("parent_hypothesis"):
            relations.append({"type": "DERIVED_FROM", "direction": "hypothesis->hypothesis", "target_type": "hypothesis", "target_id": r.get("parent_hypothesis"), "note": "parent_hypothesis recorded in ledger"})
        if study_id:
            rel = "SUPPORTS" if status == "SUPPORTED" else ("CONTRADICTS" if status == "REJECTED" else "RELATED_TO")
            relations.append({"type": rel, "direction": "study_result->hypothesis", "target_type": "study", "target_id": study_id, "note": f"hypothesis status {status}; linked phase6 study"})
            relations.append({"type": "EXTENDS", "direction": "hypothesis->study", "target_type": "experiment", "target_id": study_id, "note": "linked experiment study"})
        if alpha_id in alpha_ids:
            relations.append({"type": "DERIVED_FROM", "direction": "alpha->hypothesis", "target_type": "alpha", "target_id": alpha_id, "note": "registered alpha candidate for this hypothesis"})
        for fid in factor_ids:
            relations.append({"type": "USES_FACTOR", "direction": "hypothesis->factor", "target_type": "factor", "target_id": fid})
        versions = [h for h in p6.get("hypotheses", []) if str(h.get("hypothesis_id")) == hid]
        if len(versions) > 1:
            relations.append({"type": "SUPERSEDES", "direction": "latest_version->older_version", "target_type": "hypothesis_version", "target_id": f"{hid}@v{latest[hid].get('version')} supersedes v1", "note": "hypothesis version history"})
        out[hid] = {
            "hypothesis_id": hid,
            "version": r.get("version"),
            "versions_count": len(versions),
            "parent_hypothesis": r.get("parent_hypothesis"),
            "title": sanitize_text(r.get("title") or hid, max_len=300),
            "status": status,
            "is_refuted": status == "REJECTED",
            "source": r.get("source"),
            "recorded_at": r.get("recorded_at"),
            "updated_at": r.get("updated_at"),
            "content_hash": r.get("content_hash"),
            "hypothesis": sanitize_text(payload.get("hypothesis") or payload.get("statement") or r.get("title"), max_len=2000),
            "economic_rationale": sanitize_text(payload.get("economic_rationale"), max_len=3000),
            "expected_direction": payload.get("expected_direction"),
            "alternative_explanations": sanitize_deep(payload.get("alternative_explanations") or []),
            "acceptance_criteria": sanitize_deep(payload.get("acceptance_criteria") or []),
            "experiment_budget": sanitize_deep(payload.get("experiment_budget") or {}),
            "compute_budget": sanitize_deep(payload.get("compute_budget") or {}),
            "factor_definitions": sanitize_deep(payload.get("factor_definitions") or []),
            "dependencies": sanitize_deep(payload.get("dependencies") or []),
            "payload": sanitize_deep(payload),
            "events": [{"ts": e.get("ts"), "event": e.get("event"), "version": e.get("version"), "detail": sanitize_deep(_j(e.get("detail_json"), {}))} for e in (events_by.get(hid) or [])[-30:]],
            "critic_reviews": [
                {"review_id": c.get("review_id"), "stage": c.get("stage"), "verdict": c.get("verdict"), "reviewer": c.get("reviewer"), "created_at": c.get("created_at"), "payload": sanitize_deep(_j(c.get("payload_json"), {}))}
                for c in (critic_by.get(hid) or [])
            ],
            "relations": relations,
            "linked": {"study_id": study_id, "alpha_id": alpha_id if alpha_id in alpha_ids else None, "factors": factor_ids, "papers": []},
            "layer": "EXPLORATORY",
        }
    return out


def list_hypotheses(ctx: Any, *, q: str | None = None, status: str | None = None, refuted: bool | None = None, sort: str = "-updated_at", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    p6 = _load_phase6(ctx)
    hyps = list(_hypothesis_detail_map(p6).values())
    items = []
    for h in hyps:
        if status and h["status"] != status:
            continue
        if refuted is True and not h["is_refuted"]:
            continue
        if refuted is False and h["is_refuted"]:
            continue
        if q:
            ql = q.lower()
            hay = f"{h['hypothesis_id']} {h['title']} {h['hypothesis'] or ''} {h['economic_rationale'] or ''} {h['status']}".lower()
            if ql not in hay:
                continue
        items.append(h)
    try:
        items = sort_items(items, sort, {"updated_at": "updated_at", "recorded_at": "recorded_at", "hypothesis_id": "hypothesis_id", "status": "status", "title": "title"}, "-updated_at")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    counts = _counts([h["status"] for h in hyps])
    return envelope(ctx, {
        "available": p6.get("available", False) or bool(hyps),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "status": status, "refuted": refuted},
        "sort": sort,
        "summary": {"n_hypotheses": len(hyps), "status_counts": counts, "refuted_count": counts.get("REJECTED", 0), "supported_count": counts.get("SUPPORTED", 0), "inconclusive_count": counts.get("INCONCLUSIVE", 0), "draft_count": counts.get("DRAFT", 0)},
        "refuted": [{"hypothesis_id": h["hypothesis_id"], "title": h["title"], "status": h["status"], "updated_at": h["updated_at"], "linked": h["linked"]} for h in sorted([h for h in hyps if h["is_refuted"]], key=lambda x: str(x.get("updated_at") or ""), reverse=True)],
        "layer": "EXPLORATORY",
    }, source=SOURCE)


def get_hypothesis(ctx: Any, hypothesis_id: str) -> dict[str, Any] | None:
    p6 = _load_phase6(ctx)
    h = _hypothesis_detail_map(p6).get(hypothesis_id)
    if h is None:
        return None
    return envelope(ctx, {"available": True, "hypothesis": h}, source=SOURCE, as_of=h.get("updated_at"))


# ---------------------------------------------------------------- gaps

def list_gaps(ctx: Any, *, q: str | None = None, gap_type: str | None = None, status: str | None = None, sort: str = "-priority_score", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    p6 = _load_phase6(ctx)
    items = []
    for g in p6.get("gaps", []):
        row = {
            "gap_id": g.get("gap_id"),
            "signature": g.get("signature"),
            "title": sanitize_text(g.get("title"), max_len=300),
            "description": sanitize_text(g.get("description"), max_len=2000),
            "gap_type": g.get("gap_type"),
            "status": g.get("status"),
            "estimated_cost": g.get("estimated_cost"),
            "confidence": clean_number(g.get("confidence")),
            "priority_score": clean_number(g.get("priority_score")),
            "priority_components": sanitize_deep(_j(g.get("priority_components_json"), {})),
            "source_research_ids": sanitize_deep(_j(g.get("source_research_ids_json"), [])),
            "source_paper_ids": sanitize_deep(_j(g.get("source_paper_ids_json"), [])),
            "source_experiment_ids": sanitize_deep(_j(g.get("source_experiment_ids_json"), [])),
            "evidence_refs": sanitize_deep(_j(g.get("evidence_refs_json"), [])),
            "affected_factors": sanitize_deep(_j(g.get("affected_factors_json"), [])),
            "possible_explanations": sanitize_deep(_j(g.get("possible_explanations_json"), [])),
            "required_data": sanitize_deep(_j(g.get("required_data_json"), [])),
            "required_operators": sanitize_deep(_j(g.get("required_operators_json"), [])),
            "resolution": sanitize_text(g.get("resolution"), max_len=500),
            "created_at": g.get("created_at"),
            "updated_at": g.get("updated_at"),
            "layer": "EXPLORATORY",
        }
        if gap_type and row["gap_type"] != gap_type:
            continue
        if status and row["status"] != status:
            continue
        if q:
            ql = q.lower()
            hay = f"{row['gap_id']} {row['title']} {row['description']} {row['gap_type']} {row['status']}".lower()
            if ql not in hay:
                continue
        items.append(row)
    try:
        items = sort_items(items, sort, {"priority_score": "priority_score", "confidence": "confidence", "gap_type": "gap_type", "status": "status", "gap_id": "gap_id", "updated_at": "updated_at"}, "-priority_score")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    all_gaps = p6.get("gaps", [])
    return envelope(ctx, {
        "available": p6.get("available", False) or bool(all_gaps),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "gap_type": gap_type, "status": status},
        "sort": sort,
        "facets": {"gap_types": _counts([str(g.get("gap_type")) for g in all_gaps]), "statuses": _counts([str(g.get("status")) for g in all_gaps])},
        "summary": {"n_gaps": len(all_gaps), "open": sum(1 for g in all_gaps if g.get("status") == "OPEN")},
        "layer": "EXPLORATORY",
    }, source=SOURCE)


def get_gap(ctx: Any, gap_id: str) -> dict[str, Any] | None:
    p6 = _load_phase6(ctx)
    g = next((x for x in p6.get("gaps", []) if str(x.get("gap_id")) == gap_id), None)
    if g is None:
        return None
    res = list_gaps(ctx, q=gap_id, limit=1)
    item = res["items"][0] if res["items"] else None
    return envelope(ctx, {"available": True, "gap": item}, source=SOURCE, as_of=g.get("updated_at"))


# --------------------------------------------------------------- memory

def _memory_items(ctx: Any) -> list[dict[str, Any]]:
    p4 = _load_phase4(ctx)
    rels = p4.get("memory_relations", [])
    by_id = {int(m["id"]): m for m in p4.get("memory_items", [])}
    rel_by_item: dict[int, list[dict[str, Any]]] = {}
    for r in rels:
        src, dst = int(r.get("src_id") or 0), int(r.get("dst_id") or 0)
        rel_by_item.setdefault(src, []).append({
            "relation": r.get("relation"), "direction": "outgoing", "other_id": dst,
            "other_title": sanitize_text((by_id.get(dst) or {}).get("title"), max_len=200), "note": sanitize_text(r.get("note"), max_len=300),
        })
        rel_by_item.setdefault(dst, []).append({
            "relation": r.get("relation"), "direction": "incoming", "other_id": src,
            "other_title": sanitize_text((by_id.get(src) or {}).get("title"), max_len=200), "note": sanitize_text(r.get("note"), max_len=300),
        })
    out = []
    for m in p4.get("memory_items", []):
        mid = int(m["id"])
        out.append({
            "id": mid,
            "source_key": m.get("source_key"),
            "kind": m.get("kind"),
            "title": sanitize_text(m.get("title"), max_len=300),
            "question": sanitize_text(m.get("question"), max_len=2000),
            "hypothesis": sanitize_text(m.get("hypothesis"), max_len=2000),
            "economic_rationale": sanitize_text(m.get("economic_rationale"), max_len=2000),
            "data_used": sanitize_text(m.get("data_used"), max_len=500),
            "factors": sanitize_deep(_j(m.get("factors_json"), [])),
            "strategy_params": sanitize_deep(_j(m.get("strategy_params_json"), {})),
            "results": sanitize_deep(_j(m.get("results_json"), {})),
            "risk_metrics": sanitize_deep(_j(m.get("risk_metrics_json"), {})),
            "failure_reasons": sanitize_text(m.get("failure_reasons"), max_len=1200),
            "data_biases": sanitize_text(m.get("data_biases"), max_len=1200),
            "known_defects": sanitize_text(m.get("known_defects"), max_len=1200),
            "suitable_regimes": sanitize_text(m.get("suitable_regimes"), max_len=800),
            "unsuitable_regimes": sanitize_text(m.get("unsuitable_regimes"), max_len=800),
            "conclusion": sanitize_text(m.get("conclusion"), max_len=2000),
            "future_suggestions": sanitize_text(m.get("future_suggestions"), max_len=1200),
            "linked_experiments": sanitize_deep(_j(m.get("linked_experiments_json"), [])),
            "evidence_sources": sanitize_deep(_j(m.get("evidence_sources_json"), [])),
            "confidence": m.get("confidence"),
            "overturned_by": m.get("overturned_by"),
            "stage": m.get("stage"),
            "created_at": m.get("created_at"),
            "updated_at": m.get("updated_at"),
            "relations": rel_by_item.get(mid, []),
        })
    return out


def list_memory(ctx: Any, *, q: str | None = None, kind: str | None = None, stage: str | None = None, factor: str | None = None, limit: int = 30, offset: int = 0) -> dict[str, Any]:
    items_all = _memory_items(ctx)
    items = []
    for m in items_all:
        if kind and m["kind"] != kind:
            continue
        if stage and m["stage"] != stage:
            continue
        if factor and factor not in (m.get("factors") or []):
            continue
        if q:
            ql = q.lower()
            hay = " ".join(str(m.get(k) or "") for k in ("title", "question", "hypothesis", "economic_rationale", "conclusion", "failure_reasons", "source_key")).lower()
            if ql not in hay:
                continue
        items.append(m)
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": bool(items_all),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "kind": kind, "stage": stage, "factor": factor},
        "facets": {"kinds": _counts([str(m.get("kind")) for m in items_all]), "stages": _counts([str(m.get("stage")) for m in items_all])},
        "summary": {"n_memories": len(items_all)},
    }, source=SOURCE)


def get_memory(ctx: Any, memory_id: int) -> dict[str, Any] | None:
    m = next((x for x in _memory_items(ctx) if int(x["id"]) == int(memory_id)), None)
    if m is None:
        return None
    return envelope(ctx, {"available": True, "memory": m}, source=SOURCE, as_of=m.get("updated_at"))


# --------------------------------------------------------------- reviews

def list_reviews(ctx: Any, *, q: str | None = None, stage: str | None = None, verdict: str | None = None, source_type: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    p6, p4 = _load_phase6(ctx), _load_phase4(ctx)
    items = []
    for c in p6.get("critic_reviews", []):
        payload = _j(c.get("payload_json"), {}) or {}
        row = {
            "review_id": c.get("review_id"),
            "source_type": "PHASE6_CRITIC",
            "stage": c.get("stage"),
            "target_id": c.get("target_id"),
            "hypothesis_id": c.get("hypothesis_id"),
            "research_id": c.get("research_id"),
            "reviewer": c.get("reviewer"),
            "reviewer_role": c.get("reviewer_role") or "research critic",
            "independent_context": bool(c.get("independent_context")),
            "verdict": c.get("verdict"),
            "created_at": c.get("created_at"),
            "checks": sanitize_deep(payload.get("checks") or []),
            "summary": sanitize_text(payload.get("summary") or payload.get("verdict_reason") or payload.get("verdict_reason_zh"), max_len=1000),
            "payload": sanitize_deep(payload),
        }
        items.append(row)
    for r in p4.get("reviews", []):
        payload = _j(r.get("payload_json"), {}) or {}
        items.append({
            "review_id": r.get("review_id"),
            "source_type": "PHASE4_INDEPENDENT_REVIEW",
            "stage": "post",
            "target_id": r.get("research_id"),
            "hypothesis_id": None,
            "research_id": r.get("research_id"),
            "reviewer": r.get("reviewer_role") or "Independent Reviewer",
            "reviewer_role": r.get("reviewer_role"),
            "independent_context": bool(r.get("independent_context")),
            "verdict": r.get("verdict"),
            "created_at": r.get("created_at"),
            "checks": [],
            "summary": sanitize_text(payload.get("summary") or payload.get("anomalies_reviewed")[0] if isinstance(payload.get("anomalies_reviewed"), list) and payload.get("anomalies_reviewed") else payload.get("summary"), max_len=1000),
            "payload": sanitize_deep(payload),
        })
    filtered = []
    for r in items:
        if stage and r["stage"] != stage:
            continue
        if verdict and r["verdict"] != verdict:
            continue
        if source_type and r["source_type"] != source_type:
            continue
        if q:
            ql = q.lower()
            hay = f"{r['review_id']} {r['target_id']} {r['verdict']} {r['reviewer']} {r['summary'] or ''}".lower()
            if ql not in hay:
                continue
        filtered.append(r)
    filtered.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    page_items, page = paginate(filtered, limit, offset)
    return envelope(ctx, {
        "available": bool(items),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "stage": stage, "verdict": verdict, "source_type": source_type},
        "facets": {"verdicts": _counts([str(r.get("verdict")) for r in items]), "stages": _counts([str(r.get("stage")) for r in items]), "source_types": _counts([str(r.get("source_type")) for r in items])},
    }, source=SOURCE)


# ---------------------------------------------------------- trial ledger

def trial_ledger(ctx: Any, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    p6, p4 = _load_phase6(ctx), _load_phase4(ctx)
    families = []
    for f in p6.get("trial_families", []):
        families.append({
            "family_id": f.get("family_id"),
            "description": sanitize_text(f.get("description"), max_len=300),
            "trial_count": f.get("trial_count"),
            "hypothesis_count": f.get("hypothesis_count"),
            "used": f.get("used"),
            "budget_limit": f.get("budget_limit"),
            "observed_intervals": sanitize_deep(_j(f.get("observed_intervals_json"), [])),
            "pre_registrations": sanitize_deep(_j(f.get("pre_registrations_json"), []))[:10],
            "updated_at": f.get("updated_at"),
        })
    events = []
    for e in p6.get("trial_events", [])[:500]:
        events.append({
            "event_id": e.get("event_id"),
            "ts": e.get("ts"),
            "kind": e.get("kind"),
            "hypothesis_id": e.get("hypothesis_id"),
            "research_id": e.get("research_id"),
            "family_id": e.get("family_id"),
            "payload": sanitize_deep(_j(e.get("payload_json"), {})),
        })
    budgets = []
    for b in p6.get("budgets", []):
        budgets.append(sanitize_deep({
            "scope": b.get("scope"), "scope_id": b.get("scope_id"),
            "max_hypotheses": b.get("max_hypotheses"), "used_hypotheses": b.get("used_hypotheses"),
            "max_experiments": b.get("max_experiments"), "used_experiments": b.get("used_experiments"),
            "max_configs": b.get("max_configs"), "used_configs": b.get("used_configs"),
            "approved_by": b.get("approved_by"), "approved_at": b.get("approved_at"), "note": b.get("note"),
        }))
    attempts = p4.get("experiment_attempts", [])
    attempt_rows = [{
        "id": a.get("id"), "research_id": a.get("research_id"), "version": a.get("version"),
        "attempt_key": a.get("attempt_key"), "label": sanitize_text(a.get("label"), max_len=200),
        "status": a.get("status"), "started_at": a.get("started_at"), "finished_at": a.get("finished_at"),
        "elapsed_seconds": clean_number(a.get("elapsed_seconds")),
    } for a in attempts[:300]]
    page_events, page = paginate(events, limit, offset)
    return envelope(ctx, {
        "available": bool(families or events or budgets or attempts),
        "families": families,
        "events": page_events,
        "n_events": len(page_events),
        "total_events": len(events),
        "page": page,
        "budgets": budgets,
        "experiment_attempts": attempt_rows,
        "summary": {
            "n_families": len(families),
            "n_events": len(events),
            "n_v1_attempts": len(attempts),
            "event_kinds": _counts([str(e.get("kind")) for e in events]),
            "v1_attempt_statuses": _counts([str(a.get("status")) for a in attempts]),
            "budget": budgets,
        },
        "note": "All trials/failures are retained; budget usage is reported as recorded in the research ledger. 2016–2025 exploration is not confirmatory.",
    }, source=SOURCE)


# --------------------------------------------------------------- summary

def summary(ctx: Any, forward_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    p6 = _load_phase6(ctx)
    studies = _studies_list(ctx)
    hyps = list(_hypothesis_detail_map(p6).values())
    status_counts = _counts([h["status"] for h in hyps])
    gaps = p6.get("gaps", [])
    p4 = _load_phase4(ctx)
    memory = p4.get("memory_items", [])
    budgets = [b for b in p6.get("budgets", [])]
    budget_rows = []
    for b in budgets:
        budget_rows.append({
            "scope": b.get("scope"), "scope_id": b.get("scope_id"),
            "used_hypotheses": b.get("used_hypotheses"), "max_hypotheses": b.get("max_hypotheses"),
            "used_experiments": b.get("used_experiments"), "max_experiments": b.get("max_experiments"),
            "used_configs": b.get("used_configs"), "max_configs": b.get("max_configs"),
            "hypotheses_pct": (b.get("used_hypotheses") / b.get("max_hypotheses")) if b.get("max_hypotheses") else None,
            "experiments_pct": (b.get("used_experiments") / b.get("max_experiments")) if b.get("max_experiments") else None,
            "configs_pct": (b.get("used_configs") / b.get("max_configs")) if b.get("max_configs") else None,
        })
    completed = sum(1 for s in studies if str(s.get("status")) in ("COMPLETED", "REVIEWED", "COMPLETED_WITH_WARNINGS"))
    pending_fwd = (forward_metrics or {}).get("pending", 0) + (forward_metrics or {}).get("waiting_for_data", 0)
    kpis = {
        "completed_studies": completed,
        "total_studies": len(studies),
        "discovered_gaps": len(gaps),
        "open_gaps": sum(1 for g in gaps if g.get("status") == "OPEN"),
        "hypotheses_proposed": len(hyps),
        "hypotheses_passed": status_counts.get("SUPPORTED", 0),
        "hypotheses_refuted": status_counts.get("REJECTED", 0),
        "hypotheses_inconclusive": status_counts.get("INCONCLUSIVE", 0),
        "hypotheses_draft": status_counts.get("DRAFT", 0),
        "insufficient_evidence": status_counts.get("INCONCLUSIVE", 0),
        "pending_forward_validation": pending_fwd,
        "pending_forward_validation_detail": {
            "forward_observations_pending": pending_fwd,
            "hypotheses_awaiting_forward_validation": len(hyps),
            "true_forward_validated_alphas": 0,
        },
        "memory_items": len(memory),
        "critic_reviews_total": len(p6.get("critic_reviews", [])) + len(p4.get("reviews", [])),
        "budget_usage": budget_rows,
    }
    return envelope(ctx, {"available": True, "kpis": kpis, "hypothesis_status_counts": status_counts, "refuted_hypotheses": [
        {"hypothesis_id": h["hypothesis_id"], "title": h["title"], "updated_at": h["updated_at"], "linked": h["linked"]}
        for h in sorted([x for x in hyps if x["is_refuted"]], key=lambda x: str(x.get("updated_at") or ""), reverse=True)
    ], "layer": "EXPLORATORY"}, source=SOURCE)


def recent_findings(ctx: Any, limit: int = 5) -> list[dict[str, Any]]:
    """Compact research findings for the overview page (real ledger entries only)."""
    p6 = _load_phase6(ctx)
    hyps = list(_hypothesis_detail_map(p6).values())
    ranked = sorted(hyps, key=lambda h: (0 if h["status"] in ("SUPPORTED", "REJECTED", "INCONCLUSIVE") else 1, str(h.get("updated_at") or "")))
    out = []
    for h in sorted(ranked, key=lambda x: str(x.get("updated_at") or ""), reverse=True)[:limit]:
        out.append({
            "kind": "HYPOTHESIS",
            "id": h["hypothesis_id"],
            "title": h["title"],
            "status": h["status"],
            "summary": sanitize_text(h.get("economic_rationale") or h.get("hypothesis"), max_len=240),
            "updated_at": h.get("updated_at"),
            "link": f"/research?tab=hypotheses&id={h['hypothesis_id']}",
        })
    studies = [s for s in _studies_list(ctx) if s.get("acceptance_status") and s["acceptance_status"] != "TEXTUAL_ONLY"]
    studies.sort(key=lambda s: str(s.get("updated_at") or ""), reverse=True)
    for s in studies[: max(0, limit - len(out))]:
        out.append({
            "kind": "STUDY",
            "id": s["study_id"],
            "title": s["title"],
            "status": s.get("acceptance_status"),
            "summary": f"quality gate: {s.get('quality_gate_status') or 'N/A'}; experiments: {s.get('n_experiments')}",
            "updated_at": s.get("updated_at"),
            "link": f"/research?tab=studies&id={s['study_id']}",
        })
    return out[:limit]


def review_by_id(ctx: Any, review_id: str) -> dict[str, Any] | None:
    res = list_reviews(ctx, q=review_id, limit=200)
    r = next((x for x in res["items"] if x["review_id"] == review_id), None)
    if r is None:
        return None
    return envelope(ctx, {"available": True, "review": r}, source=SOURCE, as_of=r.get("created_at"))


__all__ = ["SOURCE", "summary", "list_studies", "get_study", "list_hypotheses", "get_hypothesis", "list_gaps", "get_gap", "list_memory", "get_memory", "list_reviews", "review_by_id", "trial_ledger", "recent_findings"]
