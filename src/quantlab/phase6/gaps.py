"""Phase 6.2 Research Gap Miner.

Deterministic, evidence-backed extraction of research gaps from the Paper
Knowledge Base, Research Memory, Factor/Experiment/Model registries, Quality
Gate reports, failed experiments, replication reports and recorded data gaps.
Twelve gap types; stable IDs; evidence references; duplicate signatures merged
(never padded).  Semantic interpretation remains with external Agents and must
be written back through the structured API.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.phase6 import common

GAP_TYPES = (
    "CONTRADICTION",
    "UNEXPLAINED_RESULT",
    "STATISTICAL_TRADING_GAP",
    "CROSS_MARKET_DIFFERENCE",
    "RESIDUAL_SIGNAL",
    "REDUNDANT_FACTOR",
    "RISK_EXPOSURE",
    "CAPACITY_LIMITATION",
    "DATA_QUALITY_GAP",
    "METHODOLOGY_GAP",
    "REGIME_DEPENDENCE",
    "REPLICATION_GAP",
)

TYPE_WEIGHTS = {
    "STATISTICAL_TRADING_GAP": 0.95,
    "DATA_QUALITY_GAP": 0.9,
    "CONTRADICTION": 0.9,
    "REPLICATION_GAP": 0.85,
    "UNEXPLAINED_RESULT": 0.85,
    "RISK_EXPOSURE": 0.8,
    "REDUNDANT_FACTOR": 0.8,
    "RESIDUAL_SIGNAL": 0.8,
    "CAPACITY_LIMITATION": 0.75,
    "CROSS_MARKET_DIFFERENCE": 0.75,
    "REGIME_DEPENDENCE": 0.7,
    "METHODOLOGY_GAP": 0.7,
}


def _memory_path(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / "research" / "phase4" / "research.sqlite"


def _kb_path(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / "papers" / "knowledge.sqlite"


def _read_memory(store: Any) -> list[dict[str, Any]]:
    p = _memory_path(store)
    if not p.exists():
        return []
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute("SELECT * FROM memory_items ORDER BY id").fetchall()]
    finally:
        con.close()
    return rows


def _read_kb(store: Any) -> dict[str, list[dict[str, Any]]]:
    p = _kb_path(store)
    if not p.exists():
        return {"entities": [], "relations": []}
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    try:
        ents = []
        for r in con.execute("SELECT * FROM entities").fetchall():
            d = dict(r)
            try:
                d["data"] = json.loads(d.get("data_json") or "{}")
            except Exception:  # noqa: BLE001
                d["data"] = {}
            ents.append(d)
        rels = [dict(r) for r in con.execute("SELECT * FROM relations").fetchall()]
    finally:
        con.close()
    return {"entities": ents, "relations": rels}


def _report_paths(store: Any) -> list[Path]:
    root = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    out = []
    if root.exists():
        for p in sorted(root.glob("*/report/report.json")):
            if "reproductions" in p.parts:
                continue
            out.append(p)
    return out


def _cand(
    *,
    gap_type: str,
    signature: str,
    title: str,
    description: str,
    source_research_ids: list[str] | None = None,
    source_paper_ids: list[str] | None = None,
    source_experiment_ids: list[str] | None = None,
    evidence_refs: list[dict[str, Any]] | None = None,
    affected_factors: list[str] | None = None,
    possible_explanations: list[str] | None = None,
    required_data: list[str] | None = None,
    required_operators: list[str] | None = None,
    estimated_cost: str = "medium",
    confidence: float = 0.6,
) -> dict[str, Any]:
    if gap_type not in GAP_TYPES:
        raise ValueError(f"unknown gap_type {gap_type}")
    return {
        "gap_type": gap_type,
        "signature": signature,
        "title": title,
        "description": description,
        "source_research_ids": sorted(set(source_research_ids or [])),
        "source_paper_ids": sorted(set(source_paper_ids or [])),
        "source_experiment_ids": sorted(set(source_experiment_ids or [])),
        "evidence_refs": evidence_refs or [],
        "affected_factors": sorted(set(affected_factors or [])),
        "possible_explanations": possible_explanations or [],
        "required_data": required_data or ["stock_bars", "adj_factors", "delistings", "trade_calendar"],
        "required_operators": required_operators or ["rank_ic", "quantile_analysis", "neutralize", "execution_cap"],
        "estimated_cost": estimated_cost,
        "confidence": round(float(confidence), 3),
    }


def _extract_from_memory(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in _read_memory(store):
        src_key = str(m.get("source_key") or f"memory_{m.get('id')}")
        title = str(m.get("title") or "")
        fail = str(m.get("failure_reasons") or "")
        fut = str(m.get("future_suggestions") or "")
        concl = str(m.get("conclusion") or "")
        text = " ".join([title, fail, fut, concl]).lower()
        if not (fail.strip() or fut.strip()) and not any(k in text for k in ("unexplained", "无法解释", "亏损", "failure")):
            continue
        try:
            factors = json.loads(m.get("factors_json") or "[]")
        except Exception:  # noqa: BLE001
            factors = []
        if not isinstance(factors, list):
            factors = []
        ref = {"artifact": "artifacts/research/phase4/research.sqlite", "memory_id": m.get("id"), "source_key": src_key, "field": "failure_reasons/future_suggestions"}
        base = {
            "source_research_ids": [src_key],
            "evidence_refs": [ref],
            "affected_factors": [str(x) for x in factors],
            "description": f"{concl}\nFailure/limitation: {fail}\nNext step noted in memory: {fut}".strip(),
            "possible_explanations": [x for x in [fail] if x][:1],
        }
        low = (title + " " + fail).lower()
        if "survivorship" in low or "幸存者" in low or "退市" in low or "bias" in low:
            out.append(_cand(
                gap_type="DATA_QUALITY_GAP", signature=f"memory:data_quality:{src_key}",
                title=f"Data-quality / bias gap from memory: {title[:80]}",
                confidence=0.85, required_data=["stock_bars", "float_shares_daily", "delistings", "adj_factors"], **base,
            ))
        elif "capacity" in low or "容量" in low or "impact" in low or "liquidity" in low or "流动性" in low:
            out.append(_cand(
                gap_type="CAPACITY_LIMITATION", signature=f"memory:capacity:{src_key}",
                title=f"Capacity / liquidity limitation from memory: {title[:80]}",
                confidence=0.8, required_data=["stock_bars", "limit_status", "trading_status_history"],
                required_operators=["execution_capacity", "adv20_amount_cap"], **base,
            ))
        elif "cost" in low or "成本" in low or "turnover" in low or "换手" in low:
            out.append(_cand(
                gap_type="METHODOLOGY_GAP", signature=f"memory:cost:{src_key}",
                title=f"Cost / turnover methodological gap from memory: {title[:80]}",
                confidence=0.75, **base,
            ))
        elif "shadow" in low or "prospective" in low or "前瞻" in low:
            out.append(_cand(
                gap_type="METHODOLOGY_GAP", signature=f"memory:prospective:{src_key}",
                title=f"Forward validation gap from memory: {title[:80]}",
                confidence=0.9, required_data=["stock_bars", "trade_calendar"], **base,
            ))
        elif "复现" in low or "replication" in low or "paper" in low:
            out.append(_cand(
                gap_type="REPLICATION_GAP", signature=f"memory:replication:{src_key}",
                title=f"Replication gap from memory: {title[:80]}",
                confidence=0.75, **base,
            ))
        elif "风险" in low or "risk" in low or "风格" in low or "style" in low or "暴露" in low:
            out.append(_cand(
                gap_type="RISK_EXPOSURE", signature=f"memory:risk:{src_key}",
                title=f"Risk-exposure gap from memory: {title[:80]}",
                confidence=0.75, **base,
            ))
        else:
            out.append(_cand(
                gap_type="UNEXPLAINED_RESULT", signature=f"memory:unexplained:{src_key}",
                title=f"Unexplained / failed result from memory: {title[:80]}",
                confidence=0.7, **base,
            ))
    return out


def _extract_from_cross_paper(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    p = Path(store.settings.artifacts_dir) / "papers" / "cross_paper" / "cross_paper_summary.json"
    if not p.exists():
        return out
    d = json.loads(p.read_text(encoding="utf-8"))
    for table_name in ("table_full", "table_aligned"):
        t = d.get(table_name) or {}
        rows = t.get("rows") or []
        # correlation clusters (one gap per distinct high-correlation cluster per window)
        clusters = t.get("similarity_clusters_abs_corr_ge_0_7") or []
        for i, cl in enumerate(clusters):
            names = sorted(str(x).split("::")[-1] for x in cl)
            if len(names) < 2:
                continue
            pair_corrs = []
            for a in cl:
                for b in cl:
                    if a < b:
                        v = (t.get("return_correlation") or {}).get(a, {}).get(b)
                        if isinstance(v, (int, float)):
                            pair_corrs.append({"a": a.split("::")[-1], "b": b.split("::")[-1], "corr": v})
            max_corr = max((abs(x["corr"]) for x in pair_corrs), default=None)
            if max_corr is not None and max_corr < 0.8:
                continue
            out.append(_cand(
                gap_type="REDUNDANT_FACTOR",
                signature=f"cross_paper:{table_name}:cluster:{i}",
                title=f"Correlated factor cluster {names} (max |corr| {max_corr:.3f}, {table_name}) — possible shared exposure",
                description=(
                    f"Monthly long-short factor return correlations within cluster {names}: {pair_corrs}. "
                    "High statistical co-movement means the factors may share one economic risk exposure; independence is not established by labels."
                ),
                source_research_ids=["phase5_cross_paper"],
                source_paper_ids=sorted({x.split("::")[0] for x in cl}),
                evidence_refs=[{"artifact": str(p), "key": f"{table_name}.similarity_clusters_abs_corr_ge_0_7", "cluster": cl, "pair_correlations": pair_corrs}],
                affected_factors=names,
                possible_explanations=["shared size/liquidity/volatility exposure", "common construction (rolling window/rank) or common universe"],
                confidence=0.9,
            ))
        # regime / subperiod instability: compare full vs aligned rows
        if table_name == "table_aligned":
            full_rows = {(r.get("paper_id"), r.get("factor")): r for r in (d.get("table_full") or {}).get("rows") or []}
            for r in rows:
                key = (r.get("paper_id"), r.get("factor"))
                fr = full_rows.get(key)
                if not fr:
                    continue
                tf = fr.get("ls_hac_t")
                ta = r.get("ls_hac_t")
                if tf is not None and ta is not None and abs(float(tf)) >= 1.5 and abs(float(ta)) < 0.7 * abs(float(tf)):
                    out.append(_cand(
                        gap_type="REGIME_DEPENDENCE",
                        signature=f"cross_paper:regime:{key[0]}:{key[1]}",
                        title=f"Effect of {key[0]}::{key[1]} weakens substantially in aligned window/later sample",
                        description=(
                            f"Long-short HAC t changes from {float(tf):.3f} (full 2016-2025) to {float(ta):.3f} "
                            f"(aligned 2019-07..2025-12) for {key[1]}; mean monthly spread {fr.get('ls_mean_monthly')} -> {r.get('ls_mean_monthly')}. "
                            "Sub-period dependence suggests regime/period sensitivity rather than a stable premium."
                        ),
                        source_research_ids=[f"phase5:{key[0]}"],
                        source_paper_ids=[key[0]],
                        evidence_refs=[{"artifact": str(p), "full": fr, "aligned": r}],
                        affected_factors=[key[1]],
                        possible_explanations=["regime change", "post-2019 liquidity/style shift", "sample length and power difference"],
                        confidence=0.75,
                    ))
    return out


def _extract_from_reports(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    reports: list[tuple[Path, dict[str, Any]]] = []
    for p in _report_paths(store):
        try:
            reports.append((p, json.loads(p.read_text(encoding="utf-8"))))
        except Exception:  # noqa: BLE001
            continue
    # aggregate statistical-vs-trading and yearly-instability gaps per study group
    # (original/cross_market/tradable/robustness variants of the same paper collapse to one gap)
    import re as _re
    groups: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for p, d in reports:
        rid = str(d.get("research_id") or p.parents[1].name)
        if rid.startswith("example_"):
            continue
        gid = _re.sub(r"_(original|cross_market|tradable|robustness)$", "", rid)
        groups.setdefault(gid, []).append((p, d))
    for gid, items in sorted(groups.items()):
        sig_feats = []
        yearly_flip = set()
        worst_cum = None
        worst_ew = None
        ev_refs = []
        for p, d in items:
            fa = d.get("factor_analysis") or {}
            ric = fa.get("rank_ic_table") or {}
            head = d.get("headline_metrics") or {}
            ew = head.get("theoretical_ew_cumulative_return")
            cum = head.get("cumulative_return")
            if cum is not None and ew is not None and float(cum) < float(ew) - 0.2:
                if worst_cum is None or float(cum) < worst_cum:
                    worst_cum = float(cum)
                    worst_ew = float(ew)
                for feat, stat in sorted(ric.items()):
                    if not isinstance(stat, dict):
                        continue
                    t = stat.get("hac_t")
                    ic = stat.get("mean_rank_ic")
                    if t is None or ic is None:
                        continue
                    if abs(float(t)) >= 2.0:
                        sig_feats.append({"research_id": d.get("research_id"), "feature": feat, "mean_rank_ic": ic, "hac_t": t, "icir_weekly": stat.get("icir_weekly")})
                    yearly = stat.get("yearly") or {}
                    signs = []
                    if yearly and len(yearly) >= 4:
                        for _y, ys in sorted(yearly.items()):
                            if isinstance(ys, dict) and ys.get("rank_ic") is not None:
                                signs.append(1 if float(ys["rank_ic"]) >= 0 else -1)
                    if signs and max(signs) != min(signs) and min(signs.count(1), signs.count(-1)) >= max(1, len(signs) // 4):
                        yearly_flip.add(f"{d.get('research_id')}:{feat}")
                ev_refs.append({"artifact": str(p), "headline_metrics": head, "rank_ic_table": {k: {"mean_rank_ic": v.get("mean_rank_ic"), "hac_t": v.get("hac_t")} for k, v in ric.items() if isinstance(v, dict)}})
        if sig_feats:
            feats = sorted({x["feature"] for x in sig_feats})
            out.append(_cand(
                gap_type="STATISTICAL_TRADING_GAP",
                signature=f"report:stat_trade:{gid}",
                title=f"{gid}: {len(feats)} feature variant(s) show significant RankIC but tradable portfolio underperforms EW ({worst_cum:.1%} vs {worst_ew:.1%})",
                description=(
                    f"Across the {gid} study variants, {len(sig_feats)} feature variant observations have |HAC t|>=2 on weekly RankIC, "
                    f"yet at least one baseline tradable portfolio earns {worst_cum:.2%} vs theoretical EW {worst_ew:.2%}. "
                    "Cross-sectional predictive power did not translate into net long-only portfolio return (ranking->selection->execution->cost loss)."
                ),
                source_research_ids=sorted({str(d.get("research_id")) for _, d in items}),
                source_experiment_ids=[str(d.get("baseline_experiment") or "baseline") for _, d in items][:5],
                evidence_refs=ev_refs[:10],
                affected_factors=feats[:30],
                possible_explanations=["extreme tail selection failure", "turnover/cost drag", "liquidity/limit/suspension frictions", "non-monotonic IC in tails", "style exposure"],
                required_operators=["rank_ic", "quantile_analysis", "execution_capacity", "attribution"],
                confidence=0.85,
            ))
        if yearly_flip:
            fl = sorted(yearly_flip)
            out.append(_cand(
                gap_type="REGIME_DEPENDENCE",
                signature=f"report:yearly_sign:{gid}",
                title=f"{gid}: RankIC sign flips across years for {len(fl)} feature variant(s)",
                description=f"Yearly RankIC changes sign in multiple years for {fl[:20]}; indicates regime dependence or limited yearly power.",
                source_research_ids=sorted({str(d.get("research_id")) for _, d in items}),
                evidence_refs=[{"artifact": str(p), "yearly_flip_features": fl[:20]} for p, _ in items][:10],
                affected_factors=sorted({x.split(":", 1)[-1] for x in fl})[:30],
                possible_explanations=["time-varying risk premium", "market regime dependence", "noise / limited yearly power"],
                confidence=0.7,
            ))
    if reports:
        n_repro = sum(1 for _, d in reports if "reproducibility" in ((d.get("quality_gate") or {}).get("inconclusive_checks") or []))
        if n_repro:
            out.append(_cand(
                gap_type="METHODOLOGY_GAP",
                signature="phase5_1:reproducibility_independent_recompute_missing",
                title=f"{n_repro} completed studies lack independent recompute evidence (reproducibility INCONCLUSIVE)",
                description=(
                    "Quality-gate reproducibility is INCONCLUSIVE in completed study reports because only traceability/artifact metadata was checked; "
                    "cache verification is not independent recompute. A no-cache isolated recompute evidence path is required."
                ),
                source_research_ids=sorted({str(d.get("research_id")) for _, d in reports if "reproducibility" in ((d.get("quality_gate") or {}).get("inconclusive_checks") or [])}),
                evidence_refs=[{"artifact": str(p), "quality_gate.reproducibility": (d.get("quality_gate") or {}).get("checks")} for p, d in reports if "reproducibility" in ((d.get("quality_gate") or {}).get("inconclusive_checks") or [])][:10],
                possible_explanations=["recompute path unimplemented/not recorded", "artifact metadata mistaken for recompute"],
                confidence=0.95,
            ))
        n_delist = sum(1 for _, d in reports if "delisting" in ((d.get("quality_gate") or {}).get("failed_checks") or []))
        if n_delist:
            out.append(_cand(
                gap_type="DATA_QUALITY_GAP",
                signature="phase5_1:delisting_alignment_0_6443",
                title="Delisting alignment audit FAIL (0.6443) across completed studies needs per-stock diagnosis",
                description=(
                    "Raw bias-audit delisting alignment is 163/253 = 0.6443 (last valid bar within 30 calendar days of official delist date) "
                    "in completed reports. Denominator includes delistings after the audit window end and long-suspension/delisting-process names; "
                    "it is an alignment metric, not simple coverage. Threshold must not be relaxed."
                ),
                source_research_ids=sorted({str(d.get("research_id")) for _, d in reports if "delisting" in ((d.get("quality_gate") or {}).get("failed_checks") or [])}),
                evidence_refs=[{"artifact": str(p), "quality_gate.delisting": next((c for c in ((d.get("quality_gate") or {}).get("checks") or []) if c.get("check_id") == "delisting"), None)} for p, d in reports if "delisting" in ((d.get("quality_gate") or {}).get("failed_checks") or [])][:10],
                affected_factors=["delisting_settlement"],
                possible_explanations=["audit denominator window bug", "suspension/delisting-process institutional gap", "missing suspension records"],
                required_data=["delistings", "stock_bars", "trading_status_history", "name_changes"],
                confidence=0.9,
            ))
    return out


def _extract_from_kb(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    kb = _read_kb(store)
    id_map = {e["entity_id"]: e for e in kb["entities"]}
    for rel in kb["relations"]:
        if rel.get("rel") != "CONTRADICTS":
            continue
        a = id_map.get(rel["src_id"], {})
        b = id_map.get(rel["dst_id"], {})
        an = str(a.get("name") or rel["src_id"])
        bn = str(b.get("name") or rel["dst_id"])
        out.append(_cand(
            gap_type="CONTRADICTION",
            signature=f"kb:contradicts:{rel.get('relation_id')}",
            title=f"Paper Knowledge Base contradiction: {an[:60]} vs {bn[:60]}",
            description=(
                f"KB relation CONTRADICTS ({rel.get('claim_type')}): {an} vs {bn}. Note: {rel.get('note')}. "
                "Resolution requires an explicit local test on the common A-share universe; cross-market evidence cannot settle a US-sample claim."
            ),
            source_paper_ids=sorted({str(a.get("paper_id")), str(b.get("paper_id"))} - {"None", "null", ""}),
            evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "relation_id": rel.get("relation_id"), "evidence_ids": rel.get("evidence_ids_json"), "note": rel.get("note")}],
            possible_explanations=["different samples/periods", "different definitions (IVOL vs MAX)", "market structure differences"],
            confidence=0.8,
        ))
    # KB replication gaps: NOT_FEASIBLE / unavailable fields
    for e in kb["entities"]:
        if e.get("entity_type") != "Replication":
            continue
        data = e.get("data") or {}
        cls = data.get("classification")
        if cls in ("NOT_FEASIBLE", "ACCESS_BLOCKED") or data.get("is_formal_original_market_replication") is False:
            pid = e.get("paper_id") or str(e.get("name"))
            if cls in ("NOT_FEASIBLE", "ACCESS_BLOCKED"):
                out.append(_cand(
                    gap_type="REPLICATION_GAP",
                    signature=f"kb:replication_not_feasible:{pid}",
                    title=f"Replication not feasible for {pid} ({cls})",
                    description=f"KB replication entity records classification={cls}; paper=" + json.dumps(data, ensure_ascii=False, default=str)[:500],
                    source_paper_ids=[str(pid)],
                    evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "entity_id": e.get("entity_id"), "data": data}],
                    possible_explanations=["full text/licensing blocked", "required fields unavailable", "original market data unavailable"],
                    confidence=0.8,
                ))
            else:
                out.append(_cand(
                    gap_type="REPLICATION_GAP",
                    signature=f"kb:cross_market_not_formal:{pid}",
                    title=f"{pid}: cross-market study is not a formal original-market replication",
                    description=f"KB replication classification={cls}, is_formal_original_market_replication=false; US original result cannot be claimed replicated on A-shares.",
                    source_paper_ids=[str(pid)],
                    evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "entity_id": e.get("entity_id"), "classification": cls, "dimensions": data.get("dimensions")}],
                    possible_explanations=["market/universe/frequency differences", "long-only engine vs long-short paper"],
                    confidence=0.85,
                ))
    # KB gaps: group unique gap categories across papers (fields/data/methodology)
    gap_entities = [e for e in kb["entities"] if e.get("entity_type") == "ResearchGap"]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for e in gap_entities:
        data = e.get("data") or {}
        dim = str(data.get("dimension") or "unknown")
        status = str(data.get("status") or "")
        if status in ("UNAVAILABLE", "PROXY"):
            grouped.setdefault(dim, []).append({"paper_id": e.get("paper_id"), "name": e.get("name"), "detail": data.get("detail"), "entity_id": e.get("entity_id")})
    for dim, items in sorted(grouped.items()):
        if dim in ("paper_market", "universe", "sample_length", "history_coverage"):
            continue  # inherent cross-market differences; kept in other structured gaps
        papers = sorted({str(x.get("paper_id")) for x in items})
        out.append(_cand(
            gap_type="DATA_QUALITY_GAP" if dim in ("fields", "data_licensing_access", "delisted_coverage", "pit_availability", "formula_support") else "METHODOLOGY_GAP",
            signature=f"kb:gap_dimension:{dim}",
            title=f"KB {dim} gap across {len(papers)} paper(s) ({len(items)} gap entities)",
            description=f"Paper KB records {len(items)} {dim} gap entities (status UNAVAILABLE/PROXY) across papers {papers}. Example: {items[0].get('detail')}",
            source_paper_ids=papers,
            evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "entity_id": x.get("entity_id"), "detail": x.get("detail")} for x in items[:8]],
            possible_explanations=[f"{dim} unavailable/proxy in local warehouse"],
            confidence=0.75,
        ))
    # KB limitations with signals
    for e in kb["entities"]:
        if e.get("entity_type") == "Limitation":
            data = e.get("data") or {}
            txt = str(e.get("name") or "")
            if any(k in txt.lower() for k in ("illiquid", "look-ahead", "small stocks", "shorting", "turnover")):
                out.append(_cand(
                    gap_type="METHODOLOGY_GAP",
                    signature=f"kb:limitation:{e.get('entity_id')}",
                    title=f"Paper limitation needs local test: {txt[:90]}",
                    description=f"Paper KB limitation ({e.get('paper_id')}): {txt}. Status {data.get('status')}.",
                    source_paper_ids=[str(e.get("paper_id"))] if e.get("paper_id") else [],
                    evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "entity_id": e.get("entity_id"), "name": txt}],
                    possible_explanations=["implementation constraints (shorting/liquidity/costs) alter original paper conclusion"],
                    confidence=0.65,
                ))
    return out


def _extract_recorded_gaps(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    # real recorded warehouse gaps (store.db.list_gaps) + known data gaps from verification
    gaps = []
    try:
        gaps = list(store.db.list_gaps())
    except Exception:  # noqa: BLE001
        gaps = []
    for g in gaps:
        try:
            d = g if isinstance(g, dict) else dict(g)
        except Exception:  # noqa: BLE001
            continue
        code = str(d.get("code") or d.get("gap_code") or "unknown")
        if code in (
            "adj_factor_unavailable", "sina_ignores_date_range", "ex_date_convention",
            "sh_bj_history_unavailable", "name_based_proxy", "recent_days_only",
            "incomplete_history", "exchange_coverage", "etf_multiplicative_factor_unavailable",
            "eastmoney_rate_limit",
        ):
            continue
        ds = str(d.get("dataset") or "")
        msg = str(d.get("message") or "")
        out.append(_cand(
            gap_type="DATA_QUALITY_GAP",
            signature=f"warehouse_gap:{code}:{ds}",
            title=f"Recorded warehouse data gap {code} ({ds})",
            description=msg[:1200],
            evidence_refs=[{"artifact": "data/meta.sqlite:gaps", "code": code, "dataset": ds, "message": msg}],
            required_data=[ds] if ds else [],
            required_operators=["data_quality_audit"],
            estimated_cost="low",
            confidence=0.9,
        ))
    # explicit Phase 2/3 documented gaps with artifact refs
    extra = [
        ("free_float_shares_delisted", "Free-float shares missing for 253/253 2016+ delisted SH/SZ names (estimated Tencent overlay only)", ["stock_bars", "float_shares_daily", "delistings"], 0.95, "data error / source coverage gap"),
        ("historical_limit_prices", "Historical limit-up/limit-down status and limit prices unavailable before recent limit-pool retention window", ["limit_status", "stock_bars"], 0.9, "theoretical limit model needed"),
        ("opening_auction_volume_impact", "Opening-auction volume, official delisting announcement dates and calibrated market impact unavailable", ["stock_bars", "delistings", "suspensions"], 0.9, "capacity numbers model-conditional"),
        ("st_sh_bj_history", "Historical ST status available only for SZSE via name-change proxy; SH/BJ ST unknown", ["st_status", "name_changes"], 0.9, "tri-state UPUNKEEP research mode"),
        ("no_ff3_vix_rf", "FF3/SMB/HML factors, VIX and CRSP value-weighted index/T-bill risk-free rate unavailable locally", ["index_bars", "stock_bars"], 0.85, "IVOL uses equal-weight market proxy; no FF3 alpha"),
        ("calendar_month_max_proxy", "Paper calendar-month MAX approximated by 21-day rolling max; may straddle month boundaries", ["stock_bars"], 0.7, "approximation"),
        ("no_short_leg", "Engine is long-only; long-short paper spreads cannot be implemented, only theoretical sort spreads", ["stock_bars"], 0.9, "capability gap"),
        ("holdout_viewed_history", "2016-2025 (and loaded 2026) history repeatedly viewed; no pristine holdout exists — exploratory only", ["stock_bars"], 0.95, "research discipline constraint"),
        ("capacity_no_calibrated_impact", "Capacity/liquidity numbers are model-conditional stress tests without calibrated impact or auction volume", ["stock_bars", "limit_status"], 0.85, "model-conditional"),
    ]
    for code, title, req, conf, expl in extra:
        out.append(_cand(
            gap_type="DATA_QUALITY_GAP" if code in ("free_float_shares_delisted", "historical_limit_prices", "opening_auction_volume_impact", "st_sh_bj_history", "no_ff3_vix_rf") else ("CAPACITY_LIMITATION" if code == "capacity_no_calibrated_impact" else "METHODOLOGY_GAP"),
            signature=f"known_gap:{code}",
            title=title,
            description=title + ". Documented data/capability gap affecting research conclusions.",
            evidence_refs=[{"artifact": "docs/DATA_COVERAGE.md", "gap": code}, {"artifact": "docs/PHASE3_2_RESULTS.md", "gap": code}],
            required_data=req,
            possible_explanations=[expl],
            estimated_cost="low",
            confidence=conf,
        ))
    return out


def _extract_cross_paper_differences(store: Any) -> list[dict[str, Any]]:
    """Cross-market differences from paper KB Result entities vs local study results."""
    out: list[dict[str, Any]] = []
    kb = _read_kb(store)
    paper_results: dict[str, list[dict[str, Any]]] = {}
    for e in kb["entities"]:
        if e.get("entity_type") == "Result":
            paper_results.setdefault(str(e.get("paper_id")), []).append(e)
    # use explicit cross-paper report comparisons in artifacts/papers/comparisons if present
    comp_dir = Path(store.settings.artifacts_dir) / "papers" / "comparisons"
    if comp_dir.exists():
        for f in sorted(comp_dir.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            pid = str(d.get("paper_id") or f.stem)
            comps = d.get("comparisons") or d.get("rows") or []
            comp_list = comps if isinstance(comps, list) else []
            if comp_list:
                out.append(_cand(
                    gap_type="CROSS_MARKET_DIFFERENCE",
                    signature=f"comparison:{pid}",
                    title=f"{pid}: {len(comp_list)} cross-market comparison(s) differ from original US evidence",
                    description=json.dumps(comp_list, ensure_ascii=False, default=str)[:2000],
                    source_paper_ids=[pid],
                    evidence_refs=[{"artifact": str(f), "comparisons": comp_list[:20]}],
                    possible_explanations=["market structure (T+1, price limits)", "universe/liquidity differences", "long-only constraint", "proxy definitions"],
                    confidence=0.7,
                ))
    # fallback: KB paper result vs local docs not structured; use KB limitations/diffs
    if not out:
        for pid, ents in sorted(paper_results.items()):
            if ents:
                out.append(_cand(
                    gap_type="CROSS_MARKET_DIFFERENCE",
                    signature=f"kb:cross_market:{pid}",
                    title=f"{pid}: US original results vs A-share cross-market implementation differ in market/universe",
                    description=f"Paper {pid} has {len(ents)} original-sample Result entities; local A-share cross-market study cannot be equated with the original US sample (market, universe, costs, shorting constraints).",
                    source_paper_ids=[pid],
                    evidence_refs=[{"artifact": "artifacts/papers/knowledge.sqlite", "paper_id": pid, "n_results": len(ents)}],
                    possible_explanations=["market structure (T+1, price limits)", "universe/liquidity differences", "long-only constraint"],
                    confidence=0.65,
                ))
    return out


def _extract_residual_signal(store: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    # find residual IC evidence in memory/failure text mentioning residual / 残差 / neutralized
    for m in _read_memory(store):
        txt = " ".join(str(m.get(k) or "") for k in ("title", "conclusion", "hypothesis", "failure_reasons", "future_suggestions"))
        if any(k in txt.lower() for k in ("residual ic", "残差", "residual", "neutraliz", "中性化")) and any(k in txt.lower() for k in ("positive", "负", "negative", "retain", "仍", "strong", "显著")):
            sk = str(m.get("source_key") or m.get("id"))
            out.append(_cand(
                gap_type="RESIDUAL_SIGNAL",
                signature=f"residual_memory:{sk}",
                title=f"Residual signal reported in memory: {str(m.get('title'))[:80]}",
                description=f"{m.get('conclusion') or ''} | {m.get('hypothesis') or ''}",
                source_research_ids=[sk],
                evidence_refs=[{"artifact": "artifacts/research/phase4/research.sqlite", "memory_id": m.get("id"), "source_key": sk}],
                possible_explanations=["residual cross-sectional predictability after controls may remain untradable or compensated by risk"],
                confidence=0.65,
            ))
    return out


def _score_priority(c: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    type_w = TYPE_WEIGHTS.get(c["gap_type"], 0.6)
    cost_w = {"low": 1.0, "medium": 0.75, "high": 0.5}.get(str(c.get("estimated_cost")), 0.7)
    ev_w = min(1.0, 0.5 + 0.1 * len(c.get("evidence_refs") or []))
    conf = float(c.get("confidence") or 0.5)
    score = round(0.35 * type_w + 0.2 * conf + 0.15 * ev_w + 0.15 * cost_w + 0.15 * 0.7, 4)
    return score, {"type_weight": type_w, "confidence": conf, "evidence_weight": ev_w, "cost_weight": cost_w, "note": "priority does not use historical backtest return"}


def _insert_gap(con: sqlite3.Connection, c: dict[str, Any], now_ts: str) -> tuple[str, bool]:
    sig = c["signature"]
    existing = con.execute("SELECT gap_id, title, description, gap_type FROM gaps WHERE signature=?", (sig,)).fetchone()
    if existing is not None:
        # update evidence-rich fields while preserving status/resolution/created_at/id
        score, comps = _score_priority(c)
        con.execute(
            """UPDATE gaps SET title=?, description=?, source_research_ids_json=?, source_paper_ids_json=?,
               source_experiment_ids_json=?, evidence_refs_json=?, affected_factors_json=?, possible_explanations_json=?,
               required_data_json=?, required_operators_json=?, estimated_cost=?, confidence=?, priority_score=?,
               priority_components_json=?, updated_at=? WHERE gap_id=?""",
            (
                c["title"], c["description"], common.to_json(c["source_research_ids"]), common.to_json(c["source_paper_ids"]),
                common.to_json(c["source_experiment_ids"]), common.to_json(c["evidence_refs"]), common.to_json(c["affected_factors"]),
                common.to_json(c["possible_explanations"]), common.to_json(c["required_data"]), common.to_json(c["required_operators"]),
                c["estimated_cost"], c["confidence"], score, common.to_json(comps), now_ts, existing["gap_id"],
            ),
        )
        return str(existing["gap_id"]), False
    gap_id = "gap_" + common.canonical_hash({"type": c["gap_type"], "signature": sig})[:12]
    score, comps = _score_priority(c)
    con.execute(
        """INSERT INTO gaps (gap_id, signature, title, description, gap_type, source_research_ids_json, source_paper_ids_json,
           source_experiment_ids_json, evidence_refs_json, affected_factors_json, possible_explanations_json, required_data_json,
           required_operators_json, estimated_cost, confidence, priority_score, priority_components_json, status, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            gap_id, sig, c["title"], c["description"], c["gap_type"], common.to_json(c["source_research_ids"]),
            common.to_json(c["source_paper_ids"]), common.to_json(c["source_experiment_ids"]), common.to_json(c["evidence_refs"]),
            common.to_json(c["affected_factors"]), common.to_json(c["possible_explanations"]), common.to_json(c["required_data"]),
            common.to_json(c["required_operators"]), c["estimated_cost"], c["confidence"], score, common.to_json(comps), "OPEN",
            now_ts, now_ts,
        ),
    )
    return gap_id, True


def _gap_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    out = {
        "gap_id": d["gap_id"],
        "signature": d["signature"],
        "title": d["title"],
        "description": d["description"],
        "gap_type": d["gap_type"],
        "source_research_ids": common.from_json(d["source_research_ids_json"]),
        "source_paper_ids": common.from_json(d["source_paper_ids_json"]),
        "source_experiment_ids": common.from_json(d["source_experiment_ids_json"]),
        "evidence_refs": common.from_json(d["evidence_refs_json"]),
        "affected_factors": common.from_json(d["affected_factors_json"]),
        "possible_explanations": common.from_json(d["possible_explanations_json"]),
        "required_data": common.from_json(d["required_data_json"]),
        "required_operators": common.from_json(d["required_operators_json"]),
        "estimated_cost": d["estimated_cost"],
        "confidence": d["confidence"],
        "priority": d["priority_score"],
        "priority_components": common.from_json(d["priority_components_json"]),
        "status": d["status"],
        "resolution": d["resolution"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }
    return out


def discover_gaps(store: Any, *, write_export: bool = True) -> dict[str, Any]:
    """Run all deterministic extractors, merge by signature, persist and export."""
    candidates: list[dict[str, Any]] = []
    candidates.extend(_extract_from_memory(store))
    candidates.extend(_extract_from_cross_paper(store))
    candidates.extend(_extract_from_reports(store))
    candidates.extend(_extract_from_kb(store))
    candidates.extend(_extract_recorded_gaps(store))
    candidates.extend(_extract_cross_paper_differences(store))
    candidates.extend(_extract_residual_signal(store))
    now_ts = common.now()
    with common.db(store) as con:
        created = 0
        for c in candidates:
            _, is_new = _insert_gap(con, c, now_ts)
            created += int(is_new)
        rows = [_gap_row(r) for r in con.execute("SELECT * FROM gaps ORDER BY priority_score DESC, gap_id").fetchall()]
    by_type: dict[str, int] = {t: 0 for t in GAP_TYPES}
    for g in rows:
        by_type[g["gap_type"]] = by_type.get(g["gap_type"], 0) + 1
    result = {
        "schema": "quantlab.research_gap_mining.v1",
        "discovered_at": now_ts,
        "candidates_extracted": len(candidates),
        "new_gaps_created": created,
        "total_gaps": len(rows),
        "by_type": by_type,
        "gaps": rows,
    }
    if write_export:
        common.write_json(common.artifacts_dir(store) / "gaps.json", result)
    return result


def list_gaps(store: Any, *, status: str | None = None, gap_type: str | None = None, min_priority: float | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with common.db(store) as con:
        q = "SELECT * FROM gaps WHERE 1=1"
        params: list[Any] = []
        if status:
            q += " AND status=?"
            params.append(status)
        if gap_type:
            q += " AND gap_type=?"
            params.append(gap_type)
        if min_priority is not None:
            q += " AND priority_score>=?"
            params.append(float(min_priority))
        q += " ORDER BY priority_score DESC, gap_id LIMIT ?"
        params.append(int(limit))
        return [_gap_row(r) for r in con.execute(q, params).fetchall()]


def get_gap(store: Any, gap_id: str) -> dict[str, Any] | None:
    with common.db(store) as con:
        r = con.execute("SELECT * FROM gaps WHERE gap_id=?", (gap_id,)).fetchone()
        return _gap_row(r) if r is not None else None


def search_gaps(store: Any, query: str, *, limit: int = 100) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    out = []
    for g in list_gaps(store, limit=1000):
        blob = " ".join([
            str(g.get("title") or ""), str(g.get("description") or ""), str(g.get("gap_type") or ""),
            " ".join(g.get("affected_factors") or []), " ".join(g.get("source_research_ids") or []),
            " ".join(g.get("source_paper_ids") or []),
        ]).lower()
        if all(tok in blob for tok in q.split() if tok):
            out.append(g)
    return out[:limit]


def prioritize_gaps(store: Any) -> dict[str, Any]:
    rows = list_gaps(store, limit=5000)
    now_ts = common.now()
    with common.db(store) as con:
        for g in rows:
            score, comps = _score_priority({
                "gap_type": g["gap_type"], "estimated_cost": g["estimated_cost"], "confidence": g["confidence"],
                "evidence_refs": g["evidence_refs"],
            })
            con.execute(
                "UPDATE gaps SET priority_score=?, priority_components_json=?, updated_at=? WHERE gap_id=?",
                (score, common.to_json(comps), now_ts, g["gap_id"]),
            )
    ranked = list_gaps(store, limit=100000)
    return {"schema": "quantlab.research_gap_priority.v1", "n_gaps": len(ranked), "ranking": [{"gap_id": g["gap_id"], "priority": g["priority"], "gap_type": g["gap_type"], "title": g["title"]} for g in ranked[:100]]}


def resolve_gap(store: Any, gap_id: str, *, status: str = "RESOLVED", resolution: str = "") -> dict[str, Any]:
    if status not in ("OPEN", "INVESTIGATING", "RESOLVED", "DUPLICATE", "ARCHIVED", "REJECTED"):
        raise ValueError(f"bad gap status {status}")
    now_ts = common.now()
    with common.db(store) as con:
        r = con.execute("SELECT * FROM gaps WHERE gap_id=?", (gap_id,)).fetchone()
        if r is None:
            raise KeyError(f"gap not found: {gap_id}")
        con.execute("UPDATE gaps SET status=?, resolution=?, updated_at=? WHERE gap_id=?", (status, resolution, now_ts, gap_id))
    g = get_gap(store, gap_id)
    export_list = list_gaps(store, limit=100000)
    common.write_json(common.artifacts_dir(store) / "gaps.json", {
        "schema": "quantlab.research_gap_mining.v1", "updated_at": now_ts, "total_gaps": len(export_list),
        "gaps": export_list,
    })
    return g or {}
