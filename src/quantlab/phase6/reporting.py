"""Phase 6 Dashboard (20 sections) and research digest (MD/HTML/JSON, 10 questions).

The dashboard and digest read real ledgers/artifacts only; they never hide
negative results or only showcase the best strategy.
"""

from __future__ import annotations

import datetime as dt
import html as html_mod
import json
from pathlib import Path
from typing import Any

from quantlab.phase6 import common, ledger


def _safe_load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _reports(store: Any) -> list[dict[str, Any]]:
    root = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    out = []
    if root.exists():
        for p in sorted(root.glob("*/report/report.json")):
            if "reproductions" in p.parts:
                continue
            d = _safe_load(p)
            if isinstance(d, dict):
                out.append({"path": str(p), "report": d})
            rs = p.parents[1] / "run_summary.json"
            if p.exists() and rs.exists() and out and out[-1]["path"] == str(p):
                out[-1]["run_summary"] = _safe_load(rs)
    return out


def _study_summaries(store: Any) -> list[dict[str, Any]]:
    """Phase 6 first-round/autonomous study docs/artifacts summaries if present."""
    root = common.artifacts_dir(store)
    for name in ("studies_summary.json", "phase6_studies_summary.json"):
        d = _safe_load(root / name) or _safe_load(common.root_path(store) / name)
        if isinstance(d, dict):
            if isinstance(d.get("studies"), list):
                return d["studies"]
            return list(d.values()) if all(isinstance(v, dict) for v in d.values()) else []
        if isinstance(d, list):
            return d
    return []


def _collect(store: Any) -> dict[str, Any]:
    from quantlab.forward import forward_status
    from quantlab.phase6 import alpha_library, critic, gaps, hypotheses, scheduler
    from quantlab.phase6.factor_factory import list_candidates

    gap_list = gaps.list_gaps(store, limit=1000)
    hyps = hypotheses.list_hypotheses(store, limit=2000)
    jobs = scheduler.list_jobs(store, limit=2000)
    reviews = critic.list_reviews(store)
    alphas = alpha_library.list_alphas(store, limit=2000)
    candidates = list_candidates(store)
    led = ledger.summary(store)
    try:
        fwd = forward_status(store)
    except Exception as exc:  # noqa: BLE001
        fwd = {"error": str(exc), "n_true_prospective": 0}
    try:
        lb = alpha_library.leaderboard(store, dimension="predictive", limit=200)
    except Exception as exc:  # noqa: BLE001
        lb = {"error": str(exc), "rows": []}
    # correlations / clusters from cross-paper + dedup artifact
    cp = _safe_load(Path(store.settings.artifacts_dir) / "papers" / "cross_paper" / "cross_paper_summary.json") or {}
    clusters = (cp.get("table_full") or {}).get("similarity_clusters_abs_corr_ge_0_7") or []
    corr = (cp.get("table_full") or {}).get("return_correlation") or {}
    # ic decay / studies from artifacts
    studies = _study_summaries(store)
    # research reports for returns/drawdown etc
    reports = _reports(store)
    run_metrics = []
    for item in reports:
        r = item.get("report") or {}
        h = r.get("headline_metrics") or {}
        qg = r.get("quality_gate") or {}
        run_metrics.append({
            "research_id": r.get("research_id"), "title": r.get("title"),
            "headline": h, "quality_gate": {"overall_status": qg.get("overall_status"), "formal_alpha_allowed": qg.get("formal_alpha_allowed"), "exploratory_allowed": qg.get("exploratory_allowed"), "failed_checks": qg.get("failed_checks"), "inconclusive_checks": qg.get("inconclusive_checks")},
            "trading_cost": r.get("trading_cost"), "yearly_returns": r.get("yearly_returns"),
            "statistical_significance": r.get("statistical_significance"), "capacity": r.get("capacity"),
        })
    # resource consumption & cache hit rate
    total_elapsed = 0.0
    peak_mem = 0.0
    nodes_cached = 0
    nodes_computed = 0
    for item in reports:
        rs = item.get("run_summary") or {}
        total_elapsed += float(rs.get("elapsed_seconds") or 0.0)
        peak_mem = max(peak_mem, float(rs.get("peak_memory_mb") or 0.0))
        nodes_cached += int(rs.get("nodes_cached") or 0)
        nodes_computed += int(rs.get("nodes_computed") or 0)
    for f in (common.artifacts_dir(store) / "queue_runs").glob("*.json"):
        d = _safe_load(f) or {}
        total_elapsed += float(d.get("elapsed_seconds") or 0.0)
        peak_mem = max(peak_mem, float(d.get("peak_memory_mb") or 0.0))
    cache_hit_rate = nodes_cached / (nodes_cached + nodes_computed) if (nodes_cached + nodes_computed) else None
    delist = _safe_load(common.artifacts_dir(store) / "delisting_audit.json") or {}
    p6_runs = []
    p4_root = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    if p4_root.exists():
        for f in sorted(p4_root.glob("phase6_*/run_summary.json")):
            d = _safe_load(f) or {}
            if d.get("status") == "COMPLETED":
                p6_runs.append(d)
    phase6_execution = {
        "n_study_configs": len(p6_runs),
        "n_experiments": int(sum(int(d.get("n_experiments") or 0) for d in p6_runs)),
        "elapsed_seconds": round(sum(float(d.get("elapsed_seconds") or 0.0) for d in p6_runs), 2),
        "peak_memory_mb": round(max([float(d.get("peak_memory_mb") or 0.0) for d in p6_runs] or [0.0]), 2),
        "n_research_reports": len(run_metrics),
    }
    return {
        "generated_at": common.now(),
        "phase6_execution": phase6_execution,
        "gaps": gap_list, "hypotheses": hyps, "jobs": jobs, "reviews": reviews,
        "alphas": alphas, "factor_candidates": candidates, "ledger": led, "forward": fwd,
        "leaderboard": lb, "correlations": corr, "clusters": clusters, "studies": studies,
        "research_reports": run_metrics, "resources": {"total_elapsed_seconds_reports_and_queue": round(total_elapsed, 3), "peak_memory_mb": round(peak_mem, 2), "nodes_cached": nodes_cached, "nodes_computed": nodes_computed, "cache_hit_rate": cache_hit_rate},
        "delisting_diagnostic": delist.get("summary") if isinstance(delist, dict) else None,
    }


def build_dashboard(store: Any, *, out_dir: Path | str | None = None) -> dict[str, Any]:
    data = _collect(store)
    out = Path(out_dir) if out_dir else common.artifacts_dir(store) / "dashboard"
    out.mkdir(parents=True, exist_ok=True)
    hyps = data["hypotheses"]
    gaps = data["gaps"]
    jobs = data["jobs"]
    lifecycle: dict[str, int] = {}
    for h in hyps:
        lifecycle[h["status"]] = lifecycle.get(h["status"], 0) + 1
    sections: list[dict[str, Any]] = []

    def sec(num: int, title: str, content: Any) -> None:
        sections.append({"section": num, "title": title, "content": content})

    sec(1, "本轮研究概览", {"research_reports": len(data["research_reports"]), "studies": len(data["studies"]), "n_gaps": len(gaps), "n_hypotheses": len(hyps), "n_trials": data["ledger"]["n_events"], "n_alphas": len(data["alphas"]), "note": "historical results are exploratory; forward validation separate"})
    sec(2, "研究缺口列表", [{"gap_id": g["gap_id"], "type": g["gap_type"], "priority": g["priority"], "status": g["status"], "title": g["title"]} for g in gaps[:50]])
    sec(3, "新假设列表", [{"hypothesis_id": h["hypothesis_id"], "version": h["version"], "status": h["status"], "source": h.get("source"), "title": h.get("title")} for h in hyps])
    sec(4, "自主发现的研究问题", [{"hypothesis_id": h["hypothesis_id"], "source": h.get("source"), "title": h.get("title"), "gaps": h.get("research_gap_ids")} for h in hyps if h.get("source") in ("AGENT_PROPOSED", "PAPER_DERIVED", "CONTRADICTION_DRIVEN", "FAILURE_DRIVEN")])
    sec(5, "假设生命周期", lifecycle)
    sec(6, "研究任务队列", {"counts": {s: sum(1 for j in jobs if j["status"] == s) for s in sorted({j["status"] for j in jobs})}, "jobs": [{"job_id": j["job_id"], "kind": j["kind"], "status": j["status"], "priority": j["priority"], "title": j["title"]} for j in jobs[:50]]})
    sec(7, "实验预算", data["ledger"]["budgets"])
    sec(8, "新增因子", [{"candidate_id": c.get("candidate_id"), "factor_id": c.get("factor_id"), "mode": c.get("mode"), "canonical_expression": c.get("canonical_expression"), "source_hypothesis": c.get("source_hypothesis")} for c in data["factor_candidates"]])
    sec(9, "因子相关性热力图", {"return_correlation_matrix": data["correlations"], "note": "Phase 5 standardized monthly long-short factor-return correlations (full window); rendered as table in HTML"})
    sec(10, "因子聚类", data["clusters"])
    sec(11, "IC 衰减曲线", [s for s in data["studies"] if s.get("study_id") == "E" or s.get("ic_decay")] or data.get("ic_decay", []))
    sec(12, "多因子比较", [{"research_id": r["research_id"], "headline": r["headline"], "quality_gate": r["quality_gate"]} for r in data["research_reports"]])
    sec(13, "收益与回撤", [{"research_id": r["research_id"], "cumulative_return": (r["headline"] or {}).get("cumulative_return"), "max_drawdown": (r["headline"] or {}).get("max_drawdown"), "sharpe": (r["headline"] or {}).get("sharpe")} for r in data["research_reports"]])
    sec(14, "成本与换手", [{"research_id": r["research_id"], "total_costs": (r["headline"] or {}).get("total_costs"), "trading_cost": r.get("trading_cost")} for r in data["research_reports"]])
    sec(15, "尾部风险", {"delisting_diagnostic": data.get("delisting_diagnostic"), "tail_study": next((s for s in data["studies"] if s.get("study_id") == "F"), None), "note": "extreme-day/stock sensitivities are ex-post diagnostics only"})
    sec(16, "失败假设", [{"hypothesis_id": h["hypothesis_id"], "status": h["status"], "title": h.get("title")} for h in hyps if h["status"] in ("REJECTED", "INCONCLUSIVE")] + [{"alpha_id": a["alpha_id"], "status": a["status"], "name": a.get("name")} for a in data["alphas"] if a["status"] in ("REJECTED", "INCONCLUSIVE")])
    sec(17, "被推翻的历史结论", [e for e in ledger.list_events(store, kind="conclusion_change", limit=500)] + [{"overturned_by": m.get("source_key"), "title": m.get("title")} for m in _memory_overturned(store)])
    sec(18, "独立研究审查", [{"review_id": r["review_id"], "stage": r["stage"], "verdict": r["verdict"], "target": r.get("research_id") or r.get("hypothesis_id"), "independent_context": r.get("independent_context")} for r in data["reviews"][-100:]])
    sec(19, "前瞻观察状态", {"forward": data["forward"], "note": "TRUE_PROSPECTIVE requires real generated_at < target open; historical backfill never counts"})
    sec(20, "下一轮研究建议", _next_suggestions(data))
    payload = {"schema": "quantlab.phase6_dashboard.v1", "generated_at": data["generated_at"], "n_sections": len(sections), "sections": sections, "raw": {k: data[k] for k in ("resources", "forward", "leaderboard", "ledger")}}
    common.write_json(out / "dashboard.json", payload)
    # simple offline HTML
    parts = ["<!doctype html><html><head><meta charset='utf-8'><title>QuantLab Phase 6 Research Dashboard</title>",
             "<style>body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:24px;color:#1c2530}h1{font-size:24px}h2{font-size:16px;margin-top:24px;border-bottom:1px solid #ddd;padding-bottom:4px}table{border-collapse:collapse;font-size:12px;margin:8px 0}td,th{border:1px solid #ccc;padding:4px 6px;vertical-align:top}pre{background:#f6f8fa;padding:8px;overflow:auto;max-height:280px;font-size:11px}.warn{background:#fff7e6;padding:8px;border-left:3px solid #d48806}</style></head><body>",
             "<h1>QuantLab Phase 6 — Autonomous Alpha Research Dashboard</h1>",
             f"<p>Generated: {html_mod.escape(str(data['generated_at']))} · offline · 20 sections · historical results are EXPLORATORY only; no broker/live trading.</p>",
             "<div class='warn'>This dashboard reports failures, unavailable evidence and negative results alongside any positives. It is not investment advice and does not claim true forward validation unless Section 19 shows real TRUE_PROSPECTIVE records.</div>"]
    for s in sections:
        parts.append(f"<h2>{s['section']}. {html_mod.escape(s['title'])}</h2>")
        content = s["content"]
        if isinstance(content, list) and content and all(isinstance(x, dict) for x in content):
            keys = sorted({k for x in content[:100] for k in x})
            # drop giant nested values for readable HTML
            show_keys = [k for k in keys if k in ("gap_id", "gap_type", "priority", "status", "title", "hypothesis_id", "version", "source", "source_hypothesis", "mode", "canonical_expression", "research_id", "alpha_id", "name", "review_id", "stage", "verdict", "target", "job_id", "kind", "factor_id", "candidate_id")] or keys[:6]
            parts.append("<table><thead><tr>" + "".join(f"<th>{html_mod.escape(str(k))}</th>" for k in show_keys) + "</tr></thead><tbody>")
            for row in content[:60]:
                parts.append("<tr>" + "".join(f"<td>{html_mod.escape(str(row.get(k, ''))[:240])}</td>" for k in show_keys) + "</tr>")
            parts.append("</tbody></table>")
        elif isinstance(content, dict) and s["section"] == 9:
            corr = content.get("return_correlation_matrix") or {}
            names = sorted(corr.keys())
            if names:
                short = [n.split("::")[-1] for n in names]
                parts.append("<table><thead><tr><th></th>" + "".join(f"<th>{html_mod.escape(x)}</th>" for x in short) + "</tr></thead><tbody>")
                for a, sa in zip(names, short, strict=False):
                    parts.append(f"<tr><th>{html_mod.escape(sa)}</th>" + "".join(f"<td>{float((corr.get(a) or {}).get(b, 0.0)):.2f}</td>" for b in names) + "</tr>")
                parts.append("</tbody></table>")
            else:
                parts.append("<pre>" + html_mod.escape(json.dumps(content, ensure_ascii=False, default=str)[:4000]) + "</pre>")
        else:
            parts.append("<pre>" + html_mod.escape(json.dumps(content, ensure_ascii=False, indent=1, default=str)[:12000]) + "</pre>")
    parts.append("</body></html>")
    (out / "dashboard.html").write_text("".join(parts), encoding="utf-8")
    return {"html": str(out / "dashboard.html"), "json": str(out / "dashboard.json"), "n_sections": len(sections)}


def _memory_overturned(store: Any) -> list[dict[str, Any]]:
    import sqlite3

    p = Path(store.settings.artifacts_dir) / "research" / "phase4" / "research.sqlite"
    if not p.exists():
        return []
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute("SELECT id, source_key, title, overturned_by FROM memory_items WHERE overturned_by IS NOT NULL AND overturned_by != ''").fetchall()]
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        con.close()
    return rows


def _next_suggestions(data: dict[str, Any]) -> list[dict[str, Any]]:
    suggestions = []
    gaps = data.get("gaps") or []
    for g in gaps[:8]:
        suggestions.append({"type": "gap", "gap_id": g["gap_id"], "priority": g["priority"], "title": g["title"]})
    fwd = data.get("forward") or {}
    if int(fwd.get("n_true_prospective") or 0) == 0:
        suggestions.append({"type": "forward", "suggestion": "start true prospective observation after warehouse data freshness is restored; never simulate timestamps"})
    if not data.get("hypotheses"):
        suggestions.append({"type": "hypothesis", "suggestion": "run structured autonomous work package (WAITING_FOR_AGENT) to propose and pre-register new hypotheses"})
    return suggestions[:12]


DIGEST_QUESTIONS = (
    "今天研究了什么？",
    "新发现了哪些问题？",
    "提出了哪些假设？",
    "实际完成多少实验？",
    "哪些假设被否定？",
    "哪些假设值得继续观察？",
    "哪些因子与已有因子重复？",
    "有哪些风险需要人工判断？",
    "一共消耗了多少时间和计算资源？",
    "下一步最有价值的研究是什么？",
)


def research_digest(store: Any, *, out_dir: Path | str | None = None) -> dict[str, Any]:
    data = _collect(store)
    out = Path(out_dir) if out_dir else common.artifacts_dir(store) / "digest"
    out.mkdir(parents=True, exist_ok=True)
    today = dt.datetime.now(dt.UTC).date().isoformat()
    hyps = data["hypotheses"]
    gaps = data["gaps"]
    jobs = data["jobs"]
    events = ledger.list_events(store, limit=5000)
    todays = [e for e in events if str(e.get("ts") or "").startswith(today)]
    p6x = data.get("phase6_execution") or {}
    n_experiments = int(p6x.get("n_experiments") or 0) + sum(int(j.get("experiments_used") or 0) for j in jobs if j["status"] == "COMPLETED")
    completed_runs = [e for e in events if e["kind"] == "run" and e["status"] == "completed"]
    rejected = [h for h in hyps if h["status"] == "REJECTED"]
    observing = [h for h in hyps if h["status"] in ("REGISTERED", "QUEUED", "RUNNING", "INCONCLUSIVE", "CRITICIZED")]
    # duplicate clusters / factor similarity evidence
    dup_gaps = [g for g in gaps if g["gap_type"] == "REDUNDANT_FACTOR"]
    risks = [g for g in gaps if g["gap_type"] in ("DATA_QUALITY_GAP", "METHODOLOGY_GAP", "CAPACITY_LIMITATION")][:10]
    res = data["resources"]
    fwd = data["forward"]
    answers = [
        {"question": DIGEST_QUESTIONS[0], "answer": f"日期 {today}: 今日 ledger 事件 {len(todays)} 条；Phase 6 已执行研究配置 {p6x.get('n_study_configs', 0)} 个（引擎累计 {p6x.get('elapsed_seconds', 0)} s），研究摘要 {len(data['studies'])} 个 / 报告 {len(data['research_reports'])} 个；独立实验配置 {n_experiments} 个；完成 run 事件 {len(completed_runs)} 条。", "evidence": {"events_today": len(todays), "completed_runs": len(completed_runs), "n_experiments": n_experiments, "phase6_execution": p6x}},
        {"question": DIGEST_QUESTIONS[1], "answer": f"Research Gap Miner 当前记录 {len(gaps)} 条有证据缺口（{len([g for g in gaps if g['status']=='OPEN'])} OPEN）；类型分布 {_count_by(gaps, 'gap_type')}。", "evidence": {"gap_ids": [g["gap_id"] for g in gaps[:10]], "by_type": _count_by(gaps, "gap_type")}},
        {"question": DIGEST_QUESTIONS[2], "answer": f"共提出 {len(hyps)} 个假设施例（含历史版本）；其中 AGENT_PROPOSED {len([h for h in hyps if h.get('source')=='AGENT_PROPOSED'])}、PAPER_DERIVED {len([h for h in hyps if h.get('source')=='PAPER_DERIVED'])}；状态分布 {_count_by(hyps, 'status')}。", "evidence": {"hypothesis_ids": [h["hypothesis_id"] for h in hyps]}},
        {"question": DIGEST_QUESTIONS[3], "answer": f"实际完成独立 backtest 实验配置 {n_experiments} 个（Phase 6 研究配置 {p6x.get('n_study_configs', 0)} 个；引擎累计 {p6x.get('elapsed_seconds', 0)} s）；研究报告 headline 数 {len(data['research_reports'])}；未运行/失败项保留在报告与队列历史中。", "evidence": {"n_experiments": n_experiments, "jobs": _count_by(jobs, "status"), "phase6_execution": p6x}},
        {"question": DIGEST_QUESTIONS[4], "answer": f"被否定假设 {len(rejected)} 个：" + "; ".join(str(h.get("title")) for h in rejected[:5]) if rejected else "当前没有被标记 REJECTED 的假设；否定性结果另见 alpha rejected / failed_experiments 报告。", "evidence": {"rejected": [{"hypothesis_id": h["hypothesis_id"], "title": h.get("title")} for h in rejected]}},
        {"question": DIGEST_QUESTIONS[5], "answer": f"值得继续观察（已注册/排队/运行/不确定）假设 {len(observing)} 个：" + "; ".join(str(h.get("title")) for h in observing[:5]) if observing else "暂无已注册待观察假设；需要独立 Agent 提出并预注册。", "evidence": {"observing": [{"hypothesis_id": h["hypothesis_id"], "status": h["status"]} for h in observing]}},
        {"question": DIGEST_QUESTIONS[6], "answer": f"因子重复证据：REDUNDANT_FACTOR gaps {len(dup_gaps)} 条；因子簇 {len(data['clusters'])} 个：{data['clusters']}；因子生成候选 {len(data['factor_candidates'])} 个（未删除任何有差异记录）。", "evidence": {"redundant_gap_ids": [g["gap_id"] for g in dup_gaps], "clusters": data["clusters"]}},
        {"question": DIGEST_QUESTIONS[7], "answer": f"需人工判断的风险：数据质量/方法/容量类缺口 {len(risks)} 条（如 {', '.join(g['gap_id'] for g in risks[:5])}）；true prospective={fwd.get('n_true_prospective', 0)}，仓库最新 bar={fwd.get('warehouse_latest_bar')}。", "evidence": {"risks": [{"gap_id": g["gap_id"], "title": g["title"]} for g in risks], "forward": fwd}},
        {"question": DIGEST_QUESTIONS[8], "answer": f"资源消耗（来自真实 artifacts/run_summary/queue_runs）：累计耗时 {res['total_elapsed_seconds_reports_and_queue']} s，峰值内存 {res['peak_memory_mb']} MB，节点缓存命中率 {res['cache_hit_rate']}（cached={res['nodes_cached']}, computed={res['nodes_computed']}）；token_budget=unknown（runtime 未暴露，不伪造统计）。", "evidence": res},
        {"question": DIGEST_QUESTIONS[9], "answer": "下一步最有价值研究：" + ("; ".join(g["title"] for g in gaps[:3]) if gaps else "补全 gap 发现与预注册流程"), "evidence": _next_suggestions(data)},
    ]
    payload = {"schema": "quantlab.research_digest.v1", "generated_at": data["generated_at"], "date": today, "questions": answers, "not_only_best_strategy": True, "n_failed_or_rejected": len(rejected) + len([a for a in data["alphas"] if a["status"] in ("REJECTED", "INCONCLUSIVE")]), "forward_status": fwd, "resources": res}
    common.write_json(out / "research_digest.json", payload)
    md = [f"# Research Digest — {today}", "", "> 历史研究均为 EXPLORATORY；真实前瞻记录数见第 8 问；不展示单一最佳策略。", ""]
    for i, a in enumerate(answers, 1):
        md.append(f"## {i}. {a['question']}")
        md.append(a["answer"])
        md.append("")
    (out / "research_digest.md").write_text("\n".join(md), encoding="utf-8")
    html_parts = ["<!doctype html><html><head><meta charset='utf-8'><title>Research Digest</title><style>body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:24px;line-height:1.5}h1{font-size:22px}h2{font-size:15px;margin-top:20px}code{background:#f4f4f4;padding:1px 3px}</style></head><body>",
                  f"<h1>Research Digest — {html_mod.escape(today)}</h1>",
                  "<p>历史研究均为 EXPLORATORY；不展示单一最佳策略；真实前瞻验证单独列出。</p>"]
    for i, a in enumerate(answers, 1):
        html_parts.append(f"<h2>{i}. {html_mod.escape(a['question'])}</h2><p>{html_mod.escape(a['answer'])}</p>")
    html_parts.append("</body></html>")
    (out / "research_digest.html").write_text("".join(html_parts), encoding="utf-8")
    return {"json": str(out / "research_digest.json"), "markdown": str(out / "research_digest.md"), "html": str(out / "research_digest.html"), "date": today, "n_questions": len(answers)}


def _count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        v = str(r.get(key) or "unknown")
        out[v] = out.get(v, 0) + 1
    return out
