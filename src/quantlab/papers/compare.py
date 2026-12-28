"""Paper-vs-local comparison and cross-paper standardized analysis helpers.

Every comparison distinguishes original paper claims (evidence-verified),
QuantLab local results, agent inference and unverified hypotheses. A local
result can SUPPORT or CONTRADICT a paper claim only through an explicit
configured comparison; missing local data yields INCONCLUSIVE, never support.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.papers.registry import PaperRegistry
from quantlab.papers.spec_gen import load_provenance
from quantlab.papers.understanding import load_understanding


def _dig(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if part == "":
            continue
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        elif isinstance(cur, list):
            if not part.isdigit() or int(part) >= len(cur):
                return None
            cur = cur[int(part)]
        else:
            return None
    return cur


def _compare_value(paper_value: Any, local_value: Any, rule: dict[str, Any]) -> dict[str, Any]:
    """Determine agreement status from explicit rule (never automatic spin)."""
    kind = str(rule.get("kind") or "sign")
    if local_value is None:
        return {"status": "INCONCLUSIVE", "reason": "local value missing"}
    try:
        pv = float(paper_value)
        lv = float(local_value)
    except (TypeError, ValueError):
        return {"status": "INCONCLUSIVE", "reason": "non-numeric comparison values"}
    if not (math.isfinite(pv) and math.isfinite(lv)):
        return {"status": "INCONCLUSIVE", "reason": "non-finite values"}
    if kind == "sign":
        if bool(rule.get("invert_local")):
            lv = -lv
        if pv == 0 or lv == 0:
            return {"status": "INCONCLUSIVE", "reason": "zero value"}
        same = (pv > 0) == (lv > 0)
        return {"status": "SUPPORTS" if same else "CONTRADICTS", "reason": f"paper sign={'+' if pv > 0 else '-'} local sign={'+' if lv > 0 else '-'}{' (local inverted to match paper 5-1 convention)' if rule.get('invert_local') else ''} ({'sign agreement' if same else 'sign disagreement'})"}
    if kind == "direction_with_threshold":
        thr = float(rule.get("threshold", 0.0))
        paper_sign = 1 if pv > 0 else (-1 if pv < 0 else 0)
        ok = (lv > thr) if paper_sign > 0 else (lv < -thr)
        return {"status": "SUPPORTS" if ok else "CONTRADICTS", "reason": f"local {lv:.6g} vs threshold |{thr}| in paper direction {paper_sign:+d}"}
    if kind == "numeric_tolerance":
        tol = float(rule.get("abs_tol", 0.0))
        rel = float(rule.get("rel_tol", 0.0))
        diff = abs(pv - lv)
        close = diff <= tol + rel * abs(pv)
        return {"status": "SUPPORTS" if close else "CONTRADICTS", "reason": f"abs diff {diff:.6g} vs tolerance {tol + rel * abs(pv):.6g}"}
    if kind == "qualitative":
        expected = str(rule.get("expected_status") or "").upper()
        return {"status": expected or "INCONCLUSIVE", "reason": rule.get("note") or "configured qualitative assessment"}
    return {"status": "INCONCLUSIVE", "reason": f"unknown comparison rule {kind!r}"}


def load_variant_artifacts(settings_or_store: Any, study_cfg: dict[str, Any]) -> dict[str, Any]:
    """Read existing run artifacts for each generated variant (missing -> null)."""
    settings = getattr(settings_or_store, "settings", settings_or_store)
    artifacts = Path(settings.artifacts_dir)
    out: dict[str, Any] = {}
    for variant, raw in (study_cfg.get("specs") or {}).items():
        research_id = ((raw.get("metadata") or {}).get("id")) if isinstance(raw, dict) else None
        if not research_id and isinstance(raw, dict) and isinstance(raw.get("spec"), dict):
            research_id = (raw["metadata"]["id"] if "metadata" in raw else None)
        rec: dict[str, Any] = {"research_id": research_id, "exists": False}
        if research_id:
            d = artifacts / "research" / "phase4_1" / research_id
            if d.exists():
                rec["exists"] = True
                rec["dir"] = str(d)
                for key, fn in (("run_summary", "run_summary.json"), ("experiments", "experiments.json"), ("plan", "plan.json"), ("report", "report/report.json")):
                    p = d / fn
                    if p.exists():
                        try:
                            rec[key] = json.loads(p.read_text(encoding="utf-8"))
                        except Exception:  # noqa: BLE001
                            rec[key] = None
            prov = load_provenance(artifacts, study_cfg.get("study_slug") or study_cfg.get("paper_id") or "", variant)
            rec["provenance"] = prov
            # methodology results saved by paper pipeline
            mp = artifacts / "papers" / "studies" / (study_cfg.get("study_slug") or study_cfg.get("paper_id") or "") / f"methods_{variant}.json"
            if mp.exists():
                try:
                    rec["methods"] = json.loads(mp.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    rec["methods"] = None
        out[variant] = rec
    return out


def build_comparison(
    settings_or_store: Any,
    registry: PaperRegistry,
    paper_id: str,
    study_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    study_cfg = study_cfg or {}
    paper = registry.get_paper(paper_id)
    if paper is None:
        raise KeyError(f"unknown paper {paper_id}")
    und = load_understanding(registry, paper_id)
    variants = load_variant_artifacts(settings_or_store, study_cfg)
    # original claims (evidence verified)
    original_results = []
    for claim in (study_cfg.get("comparison") or {}).get("original_results") or []:
        ev_ids = [str(x) for x in (claim.get("evidence_ids") or [])]
        ev_ok = bool(ev_ids)
        missing = []
        for eid in ev_ids:
            ev = registry.get_evidence(eid)
            if ev is None or ev.get("paper_id") != paper_id:
                ev_ok = False
                missing.append(eid)
        original_results.append({
            "id": claim.get("id"),
            "label": claim.get("label"),
            "value": claim.get("value"),
            "unit": claim.get("unit"),
            "period": claim.get("period"),
            "table_number": claim.get("table_number"),
            "page_number": claim.get("page_number"),
            "evidence_ids": ev_ids,
            "evidence_verified": ev_ok,
            "missing_evidence_ids": missing,
            "claim_type": "original_paper",
            "note": claim.get("note"),
        })
    # configured comparisons
    comparisons = []
    for cmp_cfg in (study_cfg.get("comparison") or {}).get("comparisons") or []:
        pclaim = next((c for c in original_results if c["id"] == cmp_cfg.get("paper_claim_id")), None)
        if pclaim is None:
            raise ValueError(f"comparison {cmp_cfg.get('id')}: unknown paper_claim_id {cmp_cfg.get('paper_claim_id')!r}")
        src = str(cmp_cfg.get("local_source") or "")
        local_val = None
        local_path = None
        if src.startswith("methods:"):
            parts = src.split(":", 2)
            variant = parts[1]
            path = parts[2] if len(parts) > 2 else ""
            base = variants.get(variant)
            local_val = _dig(base.get("methods") if base else None, path)
            local_path = f"variants.{variant}.methods.{path}"
        elif src.startswith("report:"):
            parts = src.split(":", 2)
            variant = parts[1]
            path = parts[2] if len(parts) > 2 else ""
            base = variants.get(variant)
            local_val = _dig(base.get("report") if base else None, path)
            local_path = f"variants.{variant}.report.{path}"
        elif src.startswith("run:"):
            parts = src.split(":", 2)
            variant = parts[1]
            path = parts[2] if len(parts) > 2 else ""
            base = variants.get(variant)
            local_val = _dig(base.get("run_summary") if base else None, path)
            local_path = f"variants.{variant}.run_summary.{path}"
        elif src.startswith("experiments:"):
            parts = src.split(":", 2)
            variant = parts[1]
            path = parts[2] if len(parts) > 2 else ""
            base = variants.get(variant)
            local_val = _dig(base.get("experiments") if base else None, path)
            local_path = f"variants.{variant}.experiments.{path}"
        else:
            local_val = None
        rule = cmp_cfg.get("rule") or {"kind": "qualitative", "expected_status": "INCONCLUSIVE"}
        agreement = _compare_value(pclaim.get("value"), local_val, rule)
        comparisons.append({
            "id": cmp_cfg.get("id"),
            "paper_claim_id": pclaim["id"],
            "paper_claim_value": pclaim["value"],
            "paper_claim_unit": pclaim.get("unit"),
            "paper_evidence_ids": pclaim["evidence_ids"],
            "paper_claim_verified": pclaim["evidence_verified"],
            "local_source": src,
            "local_path": local_path,
            "local_value": local_val,
            "local_claim_type": "quantlab_local",
            "comparison_claim_type": "agent_inference",
            "rule": rule,
            "status": agreement["status"],
            "reason": agreement.get("reason"),
            "note": cmp_cfg.get("note"),
        })
    # local artifact summary
    local_summary: dict[str, Any] = {}
    for variant, rec in variants.items():
        s: dict[str, Any] = {"exists": rec.get("exists"), "research_id": rec.get("research_id")}
        rep = rec.get("report") or {}
        if rep:
            s["headline_metrics"] = rep.get("headline_metrics")
            s["acceptance"] = (rep.get("statistical_significance") or {}).get("acceptance_criteria")
            s["quality_gate"] = {k: (rep.get("quality_gate") or {}).get(k) for k in ("overall_status", "formal_alpha_allowed", "exploratory_allowed", "failed_checks", "warning_checks")}
            s["plan_hash"] = rep.get("plan_hash")
            s["spec_hash"] = rep.get("spec_hash")
        rs = rec.get("run_summary") or {}
        if rs:
            s["status"] = rs.get("status")
            s["n_experiments"] = rs.get("n_experiments")
            s["elapsed_seconds"] = rs.get("elapsed_seconds")
            s["peak_memory_mb"] = rs.get("peak_memory_mb")
        if rec.get("methods"):
            m = rec["methods"]
            anal = (m.get("analyses") or {})
            s["methods"] = {
                "n_analyses": len(anal),
                "analysis_ids": sorted(anal),
                "summary_tables": {k: v.get("summary_table") for k, v in anal.items() if isinstance(v, dict) and "summary_table" in v},
                "fama_macbeth": {k: (v.get("result") or {}).get("variables") for k, v in anal.items() if isinstance(v, dict) and v.get("type") == "fama_macbeth"},
            }
        local_summary[variant] = s
    return {
        "schema": "phase5_paper_comparison_v1",
        "paper_id": paper_id,
        "paper_title": paper.get("title"),
        "study_slug": study_cfg.get("study_slug"),
        "claim_type_legend": {
            "original_paper": "as reported by the paper (evidence-linked)",
            "quantlab_local": "computed locally by QuantLab on A-share data (exploratory)",
            "agent_inference": "interpretation/comparison by the agent, not a paper or data fact",
            "unverified_hypothesis": "explicit conjecture requiring future test",
        },
        "original_results": original_results,
        "comparisons": comparisons,
        "local_summary": local_summary,
        "plan": (study_cfg.get("planning") or {}),
        "understanding_summary": None if und is None else {
            "status_counts": {s: sum(1 for f in (und.get("fields") or {}).values() if f.get("status") == s) for s in ("EXTRACTED", "VERIFIED", "AMBIGUOUS", "INFERRED", "MISSING", "CONFLICTING")},
            "n_assumptions": len(und.get("replication_assumptions") or []),
        },
        "honesty_note": "Cross-market A-share tests do not replicate the original-market (e.g. US) results; every status above is conditional on the classification in the replication plan.",
    }


def cross_paper_table(paper_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a standardized cross-paper comparison table from method results.

    Each record: {paper_id, factor, standardized: {rank_ic, icir, hac_t,
    monotonicity, ls_mean_monthly, ls_hac_t, annualized_return, sharpe, ...},
    series: list of monthly long-short returns (optional)}.
    """
    rows = []
    series_map: dict[str, np.ndarray] = {}
    for r in paper_records:
        st = r.get("standardized") or {}
        rows.append({
            "paper_id": r.get("paper_id"),
            "factor": r.get("factor"),
            "rank_ic": st.get("rank_ic"),
            "icir": st.get("icir"),
            "hac_t": st.get("hac_t"),
            "monotonicity": st.get("monotonicity"),
            "ls_mean_monthly": st.get("ls_mean_monthly"),
            "ls_hac_t": st.get("ls_hac_t"),
            "annualized_return": st.get("annualized_return"),
            "sharpe": st.get("sharpe"),
            "max_drawdown": st.get("max_drawdown"),
            "tradable_cumulative_return": st.get("tradable_cumulative_return"),
            "tradable_sharpe": st.get("tradable_sharpe"),
            "fill_rate_proxy": st.get("fill_rate_proxy"),
            "cost_drag": st.get("cost_drag"),
            "cap_industry_exposure": st.get("cap_industry_exposure"),
            "source": r.get("source"),
        })
        if r.get("series"):
            s = np.asarray([np.nan if v is None else float(v) for v in r["series"]], dtype=np.float64)
            key = f"{r.get('paper_id')}::{r.get('factor')}" if r.get("factor") else str(r.get("paper_id"))
            dates = r.get("series_dates")
            series_map[key] = (s, dates) if dates else s
    # pairwise monthly long-short return correlations (aligned by position only if same length; else prefix)
    corr: dict[str, dict[str, float | None]] = {}
    ids = sorted(series_map)
    def _aligned(a_key: str, b_key: str) -> tuple[np.ndarray, np.ndarray]:
        va, vb = series_map[a_key], series_map[b_key]
        if isinstance(va, tuple) and isinstance(vb, tuple) and va[1] and vb[1]:
            da = [str(x) for x in va[1]]
            db = [str(x) for x in vb[1]]
            mb = {d: i for i, d in enumerate(db)}
            ia, ib = [], []
            for i, d in enumerate(da):
                if d in mb:
                    ia.append(i)
                    ib.append(mb[d])
            return va[0][ia], vb[0][ib]
        sa = va[0] if isinstance(va, tuple) else va
        sb = vb[0] if isinstance(vb, tuple) else vb
        n = min(len(sa), len(sb))
        return sa[:n], sb[:n]

    for a in ids:
        corr[a] = {}
        for b in ids:
            xa, xb = _aligned(a, b)
            ok = np.isfinite(xa) & np.isfinite(xb)
            if int(ok.sum()) < 12 or np.std(xa[ok]) <= 0 or np.std(xb[ok]) <= 0:
                corr[a][b] = None
            else:
                corr[a][b] = float(np.corrcoef(xa[ok], xb[ok])[0, 1])
    # cluster factors with |corr| >= 0.7 as similar risk exposures
    clusters: list[list[str]] = []
    seen: set[str] = set()
    for a in ids:
        if a in seen:
            continue
        grp = [a]
        seen.add(a)
        for b in ids:
            if b in seen:
                continue
            c = corr.get(a, {}).get(b)
            if c is not None and abs(c) >= 0.7:
                grp.append(b)
                seen.add(b)
        clusters.append(grp)
    return {"rows": rows, "return_correlation": corr, "similarity_clusters_abs_corr_ge_0_7": clusters, "method": "factor-return correlation + sign-consistency clustering; never judge independence by name"}


__all__ = ["build_comparison", "cross_paper_table", "load_variant_artifacts"]
