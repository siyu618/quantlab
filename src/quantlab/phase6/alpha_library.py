"""Phase 6.8 Alpha Library: unified lifecycle & multi-dimensional leaderboard.

Reuses factor/model/research registries, memory and experiment artifacts.
Historical exploration success never auto-promotes an alpha to
FORWARD_VALIDATED; that transition requires real forward evidence (true
prospective count > 0).  Leaderboard reports predictive / independence /
tradability / stability / data-quality / forward-evidence dimensions separately
(never ranked by return alone).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from quantlab.phase6 import common

STATES = (
    "DRAFT",
    "REGISTERED",
    "SCREENED",
    "RESEARCHED",
    "REJECTED",
    "INCONCLUSIVE",
    "SHADOW_CANDIDATE",
    "SHADOW_RUNNING",
    "FORWARD_VALIDATED",
    "DEPRECATED",
    "ARCHIVED",
)
TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"DRAFT", "REGISTERED", "ARCHIVED"},
    "REGISTERED": {"REGISTERED", "SCREENED", "ARCHIVED", "REJECTED"},
    "SCREENED": {"SCREENED", "RESEARCHED", "REJECTED", "INCONCLUSIVE", "ARCHIVED"},
    "RESEARCHED": {"RESEARCHED", "REJECTED", "INCONCLUSIVE", "SHADOW_CANDIDATE", "ARCHIVED"},
    "REJECTED": {"REJECTED", "ARCHIVED", "SUPERSEDED"},
    "INCONCLUSIVE": {"INCONCLUSIVE", "SHADOW_CANDIDATE", "REJECTED", "ARCHIVED"},
    "SHADOW_CANDIDATE": {"SHADOW_CANDIDATE", "SHADOW_RUNNING", "REJECTED", "ARCHIVED"},
    "SHADOW_RUNNING": {"SHADOW_RUNNING", "FORWARD_VALIDATED", "REJECTED", "INCONCLUSIVE", "ARCHIVED"},
    "FORWARD_VALIDATED": {"FORWARD_VALIDATED", "DEPRECATED", "ARCHIVED"},
    "DEPRECATED": {"DEPRECATED", "ARCHIVED"},
    "ARCHIVED": {"ARCHIVED"},
}

ALPHA_FIELDS = (
    "alpha_id", "version", "name", "formula", "economic_rationale", "family", "hypothesis",
    "source_papers", "source_research", "creation_date", "required_data", "required_operators",
    "IC", "RankIC", "ICIR", "HAC_t", "annual_return", "Sharpe", "drawdown", "turnover", "cost",
    "capacity", "exposure", "correlation", "neutralized_performance", "quality_gate",
    "robustness_result", "trial_count", "statistical_adjustment", "forward_observation",
    "known_risks", "status",
)


def _normalize(payload: dict[str, Any]) -> dict[str, Any]:
    p = dict(payload)
    for f in ALPHA_FIELDS:
        p.setdefault(f, None)
    if not p.get("status"):
        p["status"] = "DRAFT"
    p.setdefault("source_papers", [])
    p.setdefault("source_research", [])
    p.setdefault("required_data", [])
    p.setdefault("required_operators", [])
    p.setdefault("known_risks", [])
    p.setdefault("forward_observation", {"true_prospective_count": 0, "status": "NO_PROSPECTIVE_RECORDS"})
    p.setdefault("quality_gate", {})
    p.setdefault("statistical_adjustment", {})
    p.setdefault("trial_count", 0)
    p.setdefault("creation_date", common.now()[:10])
    return p


def register_alpha(store: Any, payload: dict[str, Any], *, alpha_id: str | None = None, version: int = 1) -> dict[str, Any]:
    p = _normalize(payload)
    aid = str(alpha_id or p.get("alpha_id") or f"alpha_{hashlib.sha256(str(p.get('name') or p.get('formula')).encode()).hexdigest()[:10]}")
    if not p.get("name") and not p.get("formula"):
        raise ValueError("alpha requires name or formula")
    p["alpha_id"] = aid
    p["version"] = int(version)
    if p["status"] not in STATES:
        raise ValueError(f"bad alpha status {p['status']}")
    now = common.now()
    content_hash = common.canonical_hash({k: v for k, v in p.items() if k not in ("status", "created_at", "updated_at")})
    p["content_hash"] = content_hash
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM alphas WHERE alpha_id=? AND version=?", (aid, int(version))).fetchone()
        if ex is not None:
            old = common.from_json(ex["payload_json"]) or {}
            if old.get("content_hash") == content_hash:
                return _row(ex)
            if ex["status"] != "DRAFT":
                raise ValueError(f"alpha {aid} v{version} is {ex['status']} and immutable; create a new version")
        con.execute(
            "INSERT OR REPLACE INTO alphas (alpha_id, version, payload_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (aid, int(version), common.to_json(p), p["status"], now, now),
        )
        con.execute(
            "INSERT INTO alpha_events (alpha_id, version, ts, event, from_status, to_status, detail_json) VALUES (?,?,?,?,?,?,?)",
            (aid, int(version), now, "registered", None, p["status"], common.to_json({"name": p.get("name")})),
        )
        return _row(con.execute("SELECT * FROM alphas WHERE alpha_id=? AND version=?", (aid, int(version))).fetchone())


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    payload = common.from_json(d.pop("payload_json")) or {}
    payload["alpha_id"] = d["alpha_id"]
    payload["version"] = d["version"]
    payload["status"] = d["status"]
    payload["created_at"] = d["created_at"]
    payload["updated_at"] = d["updated_at"]
    return payload


def get_alpha(store: Any, alpha_id: str, *, version: int | None = None) -> dict[str, Any] | None:
    with common.db(store) as con:
        if version is None:
            r = con.execute("SELECT * FROM alphas WHERE alpha_id=? ORDER BY version DESC LIMIT 1", (alpha_id,)).fetchone()
        else:
            r = con.execute("SELECT * FROM alphas WHERE alpha_id=? AND version=?", (alpha_id, int(version))).fetchone()
        return _row(r) if r is not None else None


def list_alphas(store: Any, *, status: str | None = None, family: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM alphas ORDER BY alpha_id, version").fetchall()
    out = [_row(r) for r in rows if r["status"] == "DRAFT" or r["version"] == _latest_version(store, r["alpha_id"])]
    if status:
        out = [a for a in out if a["status"] == status]
    if family:
        out = [a for a in out if a.get("family") == family]
    return out[:limit]


def _latest_version(store: Any, alpha_id: str) -> int:
    with common.db(store) as con:
        r = con.execute("SELECT MAX(version) v FROM alphas WHERE alpha_id=?", (alpha_id,)).fetchone()
        return int(r["v"]) if r and r["v"] is not None else 1


def set_alpha_status(store: Any, alpha_id: str, status: str, *, reason: str = "", forward_evidence: dict[str, Any] | None = None, force: bool = False) -> dict[str, Any]:
    if status not in STATES:
        raise ValueError(f"bad alpha status {status}")
    a = get_alpha(store, alpha_id)
    if a is None:
        raise KeyError(f"alpha not found: {alpha_id}")
    cur = a["status"]
    if not force and status not in TRANSITIONS.get(cur, set()):
        raise ValueError(f"invalid alpha transition {cur} -> {status}")
    if status == "FORWARD_VALIDATED":
        fe = forward_evidence or a.get("forward_observation") or {}
        tp = int(fe.get("true_prospective_count") or 0)
        if tp <= 0:
            raise ValueError("FORWARD_VALIDATED requires real forward evidence with true_prospective_count > 0; historical exploration never auto-promotes")
        # also require forward source artifact evidence
        if not (fe.get("evidence_ref") or fe.get("observations")):
            raise ValueError("FORWARD_VALIDATED requires forward observation evidence reference/records")
    now = common.now()
    payload_update = None
    if status == "FORWARD_VALIDATED" and forward_evidence:
        p = dict(a)
        fo = dict(p.get("forward_observation") or {})
        fo.update(forward_evidence)
        fo["true_prospective_count"] = int(forward_evidence.get("true_prospective_count") or 0)
        p["forward_observation"] = fo
        payload_update = common.to_json(p)
    with common.db(store) as con:
        if payload_update:
            con.execute("UPDATE alphas SET status=?, payload_json=?, updated_at=? WHERE alpha_id=? AND version=?", (status, payload_update, now, alpha_id, int(a["version"])))
        else:
            con.execute("UPDATE alphas SET status=?, updated_at=? WHERE alpha_id=? AND version=?", (status, now, alpha_id, int(a["version"])))
        con.execute(
            "INSERT INTO alpha_events (alpha_id, version, ts, event, from_status, to_status, detail_json) VALUES (?,?,?,?,?,?,?)",
            (alpha_id, int(a["version"]), now, "status_change", cur, status, common.to_json({"reason": reason, "forward_evidence": forward_evidence})),
        )
    return get_alpha(store, alpha_id) or {}


def alpha_events(store: Any, alpha_id: str) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM alpha_events WHERE alpha_id=? ORDER BY id", (alpha_id,)).fetchall()
    return [{"event": r["event"], "from_status": r["from_status"], "to_status": r["to_status"], "ts": r["ts"], "detail": common.from_json(r["detail_json"]), "version": r["version"]} for r in rows]


def _metrics_from_report(report: dict[str, Any]) -> dict[str, Any]:
    head = report.get("headline_metrics") or {}
    fa = report.get("factor_analysis") or {}
    ric = fa.get("rank_ic_table") or {}
    primary = next(iter(ric.values()), {}) if isinstance(ric, dict) else {}
    mt = (report.get("statistical_significance") or {}).get("multiple_testing") or {}
    qg = report.get("quality_gate") or {}
    return {
        "IC": primary.get("ic_mean", primary.get("mean_ic")) if isinstance(primary, dict) else None,
        "RankIC": primary.get("mean_rank_ic") if isinstance(primary, dict) else None,
        "ICIR": primary.get("icir_weekly") if isinstance(primary, dict) else None,
        "HAC_t": primary.get("hac_t") if isinstance(primary, dict) else None,
        "annual_return": head.get("annualized_return"),
        "Sharpe": head.get("sharpe"),
        "drawdown": head.get("max_drawdown"),
        "cost": head.get("total_costs"),
        "quality_gate": {"overall_status": qg.get("overall_status"), "failed_checks": qg.get("failed_checks"), "inconclusive_checks": qg.get("inconclusive_checks"), "formal_alpha_allowed": qg.get("formal_alpha_allowed"), "exploratory_allowed": qg.get("exploratory_allowed")},
        "statistical_adjustment": {"multiple_testing": mt},
        "exposure": report.get("style_exposure") or report.get("attribution") or {},
        "robustness_result": report.get("robustness") or {},
        "capacity": report.get("capacity") or {},
        "source_papers": [],
        "source_research": [str(report.get("research_id"))],
        "known_risks": list(report.get("known_limitations") or []),
        "formula": report.get("baseline_experiment") or "",
        "economic_rationale": (report.get("hypotheses") or {}).get("economic_rationale") if isinstance(report.get("hypotheses"), dict) else None,
        "hypothesis": (report.get("hypotheses") or {}).get("H1") if isinstance(report.get("hypotheses"), dict) else None,
        "family": (report.get("experiment_design") or {}).get("type") or "default",
    }


def register_from_research(store: Any, research_id: str, *, alpha_id: str | None = None, family: str | None = None, source_papers: list[str] | None = None, hypothesis_id: str | None = None) -> dict[str, Any]:
    """Create/refresh an Alpha Library record from a completed Spec V2 report (lifecycle <= RESEARCHED)."""
    from quantlab.phase6 import ledger

    root = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    rp = root / research_id / "report" / "report.json"
    if not rp.exists():
        raise KeyError(f"report not found for research_id={research_id}")
    report = json.loads(rp.read_text(encoding="utf-8"))
    m = _metrics_from_report(report)
    ev = ledger.list_events(store, research_id=research_id, limit=1000)
    trial_count = len([e for e in ev if e["kind"] in ("run", "parameter_tried", "direction_tried")])
    status = "RESEARCHED"
    acc = report.get("acceptance") or ((report.get("statistical_significance") or {}).get("acceptance_criteria")) or {}
    if acc.get("status") == "MET":
        status = "RESEARCHED"
    elif int(acc.get("n_rejection_triggered") or 0) > 0 or acc.get("status") == "REJECTED":
        status = "REJECTED"
    elif acc.get("status") == "NOT_MET":
        status = "INCONCLUSIVE"
    payload = {
        "name": report.get("title") or research_id,
        "formula": m.get("formula"),
        "economic_rationale": m.get("economic_rationale"),
        "family": family or m.get("family"),
        "hypothesis": m.get("hypothesis"),
        "source_papers": source_papers or m.get("source_papers") or [],
        "source_research": [research_id],
        "required_data": ["stock_bars", "adj_factors", "stock_dividends", "trade_calendar", "delistings"],
        "required_operators": ["expression", "next_open_execution", "transaction_cost", "rank_ic"],
        "IC": m.get("IC"), "RankIC": m.get("RankIC"), "ICIR": m.get("ICIR"), "HAC_t": m.get("HAC_t"),
        "annual_return": m.get("annual_return"), "Sharpe": m.get("Sharpe"), "drawdown": m.get("drawdown"),
        "turnover": None, "cost": m.get("cost"), "capacity": m.get("capacity"), "exposure": m.get("exposure"),
        "correlation": None, "neutralized_performance": None,
        "quality_gate": m.get("quality_gate"), "robustness_result": m.get("robustness_result"),
        "trial_count": trial_count, "statistical_adjustment": m.get("statistical_adjustment"),
        "forward_observation": {"true_prospective_count": 0, "status": "NO_TRUE_PROSPECTIVE_RECORDS", "note": "historical exploration only; forward observation not claimed"},
        "known_risks": m.get("known_risks") or [],
        "status": "DRAFT",
        "hypothesis_id": hypothesis_id,
    }
    aid = alpha_id or f"alpha_{research_id}"
    # new version if existing and content differs, parent lineage retained
    with common.db(store) as con:
        ex = con.execute("SELECT MAX(version) v FROM alphas WHERE alpha_id=?", (aid,)).fetchone()
    ver = int(ex["v"]) + 1 if ex and ex["v"] is not None else 1
    out = register_alpha(store, payload, alpha_id=aid, version=ver)
    # move through lifecycle without auto-forward promotion
    for target in ("REGISTERED", "SCREENED", status):
        out = set_alpha_status(store, aid, target, reason="registered from completed Spec V2 research report")
    return out


def compare_alphas(store: Any, ids: list[str]) -> dict[str, Any]:
    rows = []
    for aid in ids:
        a = get_alpha(store, aid)
        if a is None:
            rows.append({"alpha_id": aid, "error": "not found"})
        else:
            rows.append({"alpha_id": aid, "name": a.get("name"), "status": a.get("status"), "dimensions": alpha_dimensions(a), "metrics": {k: a.get(k) for k in ("IC", "RankIC", "ICIR", "HAC_t", "annual_return", "Sharpe", "drawdown", "turnover", "cost")}})
    return {"alphas": rows, "note": "dimensions reported separately; not ranked by return alone"}


def alpha_dimensions(a: dict[str, Any]) -> dict[str, Any]:
    """Split evidence into predictive / independence / tradability / stability / data quality / forward."""
    qg = a.get("quality_gate") or {}
    fe = a.get("forward_observation") or {}
    ic_t = a.get("HAC_t")
    rank_ic = a.get("RankIC")
    sharpe = a.get("Sharpe")
    ann = a.get("annual_return")
    mt = (a.get("statistical_adjustment") or {}).get("multiple_testing") or {}
    exposure = a.get("exposure") or {}
    predictive = {
        "RankIC": rank_ic, "ICIR": a.get("ICIR"), "HAC_t": ic_t,
        "score": (abs(float(ic_t)) / 2.0 if isinstance(ic_t, (int, float)) else 0.0),
        "significant_hac": bool(isinstance(ic_t, (int, float)) and abs(float(ic_t)) >= 2.0),
        "multiple_testing_available": bool(mt.get("n_tests")),
        "note": "predictive evidence is cross-sectional IC only; not tradable evidence",
    }
    independence = {
        "residual_ic": a.get("neutralized_performance"),
        "correlation": a.get("correlation"),
        "exposure_available": bool(exposure),
        "score": 0.0 if not a.get("neutralized_performance") else 0.5,
        "note": "independence requires residual/neutralized IC and low correlation vs existing factors; unavailable -> not claimed",
    }
    tradability = {
        "annual_return": ann, "Sharpe": sharpe, "drawdown": a.get("drawdown"),
        "turnover": a.get("turnover"), "cost": a.get("cost"), "capacity": a.get("capacity"),
        "score": (min(1.0, max(0.0, float(sharpe) / 2.0)) if isinstance(sharpe, (int, float)) else 0.0),
        "note": "historical net returns are exploratory; capacity model-conditional",
    }
    rob = a.get("robustness_result") or {}
    stability = {
        "robustness_available": bool(rob), "score": 0.5 if rob else 0.0,
        "note": "subperiod/parameter stability evidence if present",
    }
    data_quality = {
        "overall_status": qg.get("overall_status"),
        "failed_checks": qg.get("failed_checks"),
        "inconclusive_checks": qg.get("inconclusive_checks"),
        "score": 1.0 if qg.get("overall_status") == "PASS" else (0.5 if qg.get("overall_status") == "WARNING" else 0.0),
        "note": "QG WARNING / delisting data-quality caveats disclosed",
    }
    tp = int(fe.get("true_prospective_count") or 0)
    forward = {
        "true_prospective_count": tp, "status": fe.get("status"),
        "score": 1.0 if tp > 0 else 0.0,
        "note": "historical exploration never counts as forward evidence",
    }
    return {"predictive": predictive, "independence": independence, "tradability": tradability, "stability": stability, "data_quality": data_quality, "forward_evidence": forward}


DIMENSIONS = ("predictive", "independence", "tradability", "stability", "data_quality", "forward_evidence")


def leaderboard(store: Any, *, dimension: str = "predictive", include_rejected: bool = True, limit: int = 100) -> dict[str, Any]:
    if dimension not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {DIMENSIONS}")
    alphas = list_alphas(store, limit=5000)
    if not include_rejected:
        alphas = [a for a in alphas if a["status"] not in ("REJECTED", "ARCHIVED")]
    rows = []
    for a in alphas:
        dims = alpha_dimensions(a)
        rows.append({
            "alpha_id": a["alpha_id"], "name": a.get("name"), "status": a["status"],
            "family": a.get("family"), "dimension_scores": {d: dims[d]["score"] for d in DIMENSIONS},
            "dimensions": dims,
        })
    ranked = sorted(rows, key=lambda r: (-r["dimension_scores"][dimension], r["alpha_id"]))
    for i, r in enumerate(ranked):
        r[f"rank_by_{dimension}"] = i + 1
    return {
        "schema": "quantlab.alpha_leaderboard.v1",
        "rank_dimension": dimension,
        "rows": ranked[: int(limit)],
        "dimensions": list(DIMENSIONS),
        "note": "leaderboard separates predictive/independence/tradability/stability/data-quality/forward evidence; composite rankings that hide failures are not provided; historical results are exploratory and not investment advice",
    }


def alpha_lineage(store: Any, alpha_id: str) -> dict[str, Any]:
    a = get_alpha(store, alpha_id)
    if a is None:
        raise KeyError(f"alpha not found: {alpha_id}")
    return {
        "alpha_id": alpha_id, "version": a["version"], "status": a["status"],
        "source_research": a.get("source_research"), "hypothesis_id": a.get("hypothesis_id"),
        "source_papers": a.get("source_papers"), "family": a.get("family"),
        "events": alpha_events(store, alpha_id),
        "lineage_chain": [
            f"alpha:{alpha_id}@v{a['version']}",
            f"research:{','.join(a.get('source_research') or [])}",
            f"hypothesis:{a.get('hypothesis_id')}",
            f"papers:{','.join(a.get('source_papers') or [])}",
        ],
    }


def candidates(store: Any) -> list[dict[str, Any]]:
    return [a for a in list_alphas(store, limit=5000) if a["status"] in ("SCREENED", "RESEARCHED", "SHADOW_CANDIDATE", "SHADOW_RUNNING")]


def rejected(store: Any) -> list[dict[str, Any]]:
    return list_alphas(store, status="REJECTED", limit=5000)


def families(store: Any) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for a in list_alphas(store, limit=5000):
        fam = str(a.get("family") or "unassigned")
        out.setdefault(fam, []).append({"alpha_id": a["alpha_id"], "version": a["version"], "status": a["status"], "name": a.get("name")})
    return out
