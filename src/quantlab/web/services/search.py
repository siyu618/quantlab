"""Global search across accounts, factors, alphas, studies, hypotheses, gaps,
experiments, papers, datasets and daily tasks (all mode-aware, read-only)."""

from __future__ import annotations

from typing import Any

from quantlab.web.serializers.common import envelope, sanitize_text

SOURCE = "mode-scoped read-only search"


def search(ctx: Any, q: str, *, types: list[str] | None = None, limit: int = 5) -> dict[str, Any]:
    term = (q or "").strip()
    if not term:
        raise ValueError("query parameter q is required")
    if len(term) > 120:
        raise ValueError("query too long (max 120 chars)")
    limit = max(1, min(int(limit), 20))
    wanted = set(types) if types else None
    groups: list[dict[str, Any]] = []

    def _add(group_type: str, label: str, items: list[dict[str, Any]]) -> None:
        if wanted is not None and group_type not in wanted:
            return
        if items:
            groups.append({"type": group_type, "label": label, "items": items[:limit], "total": len(items)})

    try:
        from quantlab.web.services import paper

        res = paper.list_accounts(ctx, q=term, limit=limit)
        _add("account", "Paper Accounts", [{
            "id": a["account_id"], "title": f"{a['account_id']} · {a['strategy_id']}",
            "subtitle": f"{a['status']} · NAV {a['nav']} · layer {a['layer']}",
            "link": f"/paper/accounts/{a['account_id']}", "badge": a["account_type"],
        } for a in res.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import factors

        res = factors.list_factors(ctx, q=term, limit=limit)
        _add("factor", "Factors", [{
            "id": f["factor_id"], "title": f["factor_id"], "subtitle": f"{f['name']} · {f['family']} · lifecycle {f['lifecycle']}",
            "link": f"/alpha-library/factors/{f['factor_id']}", "badge": "FACTOR",
        } for f in res.get("items", [])])
        ares = factors.list_alphas(ctx, q=term, limit=limit)
        _add("alpha", "Alpha Candidates", [{
            "id": a["alpha_id"], "title": a["alpha_id"], "subtitle": f"{a['status']} · primary metric {a['primary_metric_status']}",
            "link": f"/alpha-library?tab=alphas&id={a['alpha_id']}", "badge": "ALPHA",
        } for a in ares.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import research

        res = research.list_studies(ctx, q=term, limit=limit)
        _add("study", "Studies", [{
            "id": s["study_id"], "title": s["title"], "subtitle": f"{s['status']} · {s['origin']} · acceptance {s.get('acceptance_status') or 'N/A'}",
            "link": f"/research?tab=studies&id={s['study_id']}", "badge": "STUDY",
        } for s in res.get("items", [])])
        hres = research.list_hypotheses(ctx, q=term, limit=limit)
        _add("hypothesis", "Hypotheses", [{
            "id": h["hypothesis_id"], "title": h["title"], "subtitle": f"{h['status']} · {h['hypothesis_id']}",
            "link": f"/research?tab=hypotheses&id={h['hypothesis_id']}", "badge": h["status"],
        } for h in hres.get("items", [])])
        gres = research.list_gaps(ctx, q=term, limit=limit)
        _add("gap", "Research Gaps", [{
            "id": g["gap_id"], "title": g["title"], "subtitle": f"{g['gap_type']} · {g['status']} · priority {g['priority_score']}",
            "link": f"/research?tab=gaps&id={g['gap_id']}", "badge": "GAP",
        } for g in gres.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import experiments

        res = experiments.list_experiments(ctx, q=term, limit=limit)
        _add("experiment", "Experiments", [{
            "id": e["run_id"], "title": e["run_id"], "subtitle": f"{e['layer']} · strategy {e.get('strategy') or 'N/A'} · cum {e.get('metrics', {}).get('cumulative_return')}",
            "link": f"/experiments/{e['run_id']}", "badge": e["layer"],
        } for e in res.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import papers

        res = papers.list_papers(ctx, q=term, limit=limit)
        _add("paper", "Papers", [{
            "id": p["paper_id"], "title": p["title"], "subtitle": f"{p.get('publication_year') or ''} · {p.get('journal') or ''} · {p.get('replication_status')}",
            "link": f"/papers/{p['paper_id']}", "badge": "PAPER",
        } for p in res.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import data_center

        res = data_center.list_datasets(ctx, q=term, limit=limit)
        _add("dataset", "Datasets", [{
            "id": d["dataset"], "title": d["dataset"], "subtitle": f"{d['rows']} rows · {d['min_date']}..{d['max_date']} · {d.get('readiness_status') or 'N/A'}",
            "link": f"/data-center?dataset={d['dataset']}", "badge": "DATASET",
        } for d in res.get("items", [])])
        sres = data_center.list_stocks(ctx, q=term, limit=limit)
        _add("stock", "Stocks", [{
            "id": s["symbol"], "title": f"{s['symbol']} {s.get('name') or ''}", "subtitle": f"{s.get('exchange') or ''}/{s.get('board') or ''} · {s.get('industry') or 'N/A'}",
            "link": f"/data-center?stock={s['symbol']}", "badge": "STOCK",
        } for s in sres.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.web.services import operations

        res = operations.daily_runs(ctx, q=term, limit=limit)
        _add("task", "Daily Tasks", [{
            "id": t["pipeline_run_id"], "title": f"{t['pipeline_run_id']} ({t['trading_date']})", "subtitle": f"{t['status']} · mode {t['mode']}",
            "link": f"/operations?tab=pipeline&run_id={t['pipeline_run_id']}", "badge": "TASK",
        } for t in res.get("items", [])])
    except Exception:  # noqa: BLE001
        pass
    total = sum(g["total"] for g in groups)
    return envelope(ctx, {
        "available": True,
        "query": sanitize_text(term, max_len=120),
        "total": total,
        "groups": groups,
        "n_groups": len(groups),
    }, source=SOURCE)


__all__ = ["search", "SOURCE"]
