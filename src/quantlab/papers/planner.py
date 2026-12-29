"""Replication feasibility planner (paper vs QuantLab A-share platform).

Derives per-dimension status EXACT / APPROXIMATE / PROXY / UNAVAILABLE /
NOT_APPLICABLE, classifies the study as EXACT_REPLICATION / CLOSE_REPLICATION /
CONCEPTUAL_REPLICATION / CROSS_MARKET_REPLICATION / EXTENSION / NOT_FEASIBLE,
and writes replication_plan.yaml, data_gap_report.json,
capability_gap_report.json and methodology_diff.json. Missing full text or
unexpressible formulas can never be labelled a formal replication.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import yaml

from quantlab.papers.registry import PaperRegistry

DIMENSION_STATUSES = ("EXACT", "APPROXIMATE", "PROXY", "UNAVAILABLE", "NOT_APPLICABLE")
CLASSIFICATIONS = (
    "EXACT_REPLICATION", "CLOSE_REPLICATION", "CONCEPTUAL_REPLICATION",
    "CROSS_MARKET_REPLICATION", "EXTENSION", "NOT_FEASIBLE",
)

DIMENSIONS = [
    "paper_market", "universe", "fields", "frequency", "sample_length",
    "history_coverage", "pit_availability", "delisted_coverage",
    "financial_coverage", "industry_classification", "trading_rules", "costs",
    "short_capability", "formula_support", "stats_support", "model_training",
    "data_licensing_access",
]

LOCAL_MARKET_DEFAULT = "A-share SH/SZ"
LOCAL_WAREHOUSE_START = "2016-01-01"
LOCAL_WAREHOUSE_END = "2025-12-31"

DEFAULT_DIMENSIONS: dict[str, dict[str, Any]] = {
    "paper_market": {"status": "APPROXIMATE", "note": "paper market must match local A-share SH/SZ for exact replication; different market => CROSS_MARKET_REPLICATION"},
    "universe": {"status": "APPROXIMATE", "note": "local PIT SH/SZ universe with listing-age/ST/suspension filters; paper universe (e.g. NYSE/AMEX/NASDAQ) differs"},
    "fields": {"status": "EXACT", "note": "derived from formula translations"},
    "frequency": {"status": "APPROXIMATE", "note": "local engine supports daily/weekly/monthly rebalance; monthly aggregation approximated with trading-day windows"},
    "sample_length": {"status": "APPROXIMATE", "note": f"local warehouse covers {LOCAL_WAREHOUSE_START}..{LOCAL_WAREHOUSE_END}; paper sample may differ"},
    "history_coverage": {"status": "APPROXIMATE", "note": "warehouse history generally 2015+; earlier paper periods unavailable"},
    "pit_availability": {"status": "APPROXIMATE", "note": "PIT universe/industry present; ST SH/BJ unknown; industry coverage limited before 2019; float overlay estimated for delisted"},
    "delisted_coverage": {"status": "APPROXIMATE", "note": "delisted names included and settled at last close/haircut; delisted float shares estimated overlay (never official)"},
    "financial_coverage": {"status": "NOT_APPLICABLE", "note": "price/volume/amount/PIT market-cap fields available; fundamentals (book value, earnings) not in warehouse"},
    "industry_classification": {"status": "APPROXIMATE", "note": "PIT CSRC industry available; paper classification (SIC/FF) differs"},
    "trading_rules": {"status": "APPROXIMATE", "note": "local T+1, board lots, price limits, next-open execution, suspension rules differ from US markets"},
    "costs": {"status": "APPROXIMATE", "note": "local commission/stamp duty/transfer/slippage model applied; paper cost assumptions may differ"},
    "short_capability": {"status": "NOT_APPLICABLE", "note": "local long-only constraint; if paper is long-short, theoretical long-short and tradable long-only are reported separately"},
    "formula_support": {"status": "EXACT", "note": "derived from formula translation validation"},
    "stats_support": {"status": "EXACT", "note": "generic paper-method analytics (quantile sorts, Fama-MacBeth, HAC, overlapping portfolios, sub-period/rolling)"},
    "model_training": {"status": "NOT_APPLICABLE", "note": "no model training in paper"},
    "data_licensing_access": {"status": "EXACT", "note": "legal public full text available locally; not redistributed"},
}


def _dimension_norm(dim: str, status: str, note: str | None) -> dict[str, Any]:
    st = str(status).upper()
    if st not in DIMENSION_STATUSES:
        raise ValueError(f"dimension {dim}: status must be one of {DIMENSION_STATUSES}")
    return {"status": st, "detail": note or DEFAULT_DIMENSIONS[dim]["note"]}


def build_feasibility(
    paper: dict[str, Any],
    *,
    understanding: dict[str, Any] | None = None,
    formula_validations: list[dict[str, Any]] | None = None,
    planning: dict[str, Any] | None = None,
    registry: PaperRegistry | None = None,
) -> dict[str, Any]:
    plan_cfg = planning or {}
    dims: dict[str, dict[str, Any]] = {k: {"status": v["status"], "detail": v["note"]} for k, v in DEFAULT_DIMENSIONS.items()}
    # market
    market_txt = " ".join(str(x or "") for x in [
        paper.get("market"), paper.get("title"),
        ((understanding or {}).get("fields", {}).get("market", {}) or {}).get("value") if understanding else None,
    ]).lower()
    is_local_market = any(tok in market_txt for tok in ("china", "a-share", "a share", "chinese", "shanghai", "shenzhen"))
    if is_local_market:
        dims["paper_market"] = _dimension_norm("paper_market", "EXACT", "paper studies A-share / Chinese market")
        dims["universe"] = _dimension_norm("universe", "APPROXIMATE", "paper A-share universe adapted to local PIT SH/SZ filters")
    else:
        dims["paper_market"] = _dimension_norm("paper_market", "APPROXIMATE", "paper market is not A-share; local study is CROSS_MARKET_REPLICATION (original-market result cannot be replicated with A-share data)")
    # fields / formula support from validations
    fvals = formula_validations or []
    if fvals:
        trans = [fv.get("translation", fv) for fv in fvals]
        vals = [fv.get("validation", {}) for fv in fvals]
        gaps = [t for t in trans if t.get("status") == "CAPABILITY_GAP"]
        invalid = [t for t in trans if t.get("status") == "INVALID_EVIDENCE"]
        failed = [v for v in vals if v.get("status") == "FAIL"]
        if gaps and len(gaps) == len(trans):
            dims["formula_support"] = _dimension_norm("formula_support", "UNAVAILABLE", f"all {len(gaps)} formula(s) cannot be expressed with current operators/fields: {[g.get('formula_id') for g in gaps]}")
            dims["fields"] = _dimension_norm("fields", "UNAVAILABLE", "required fields/operators unavailable for every core formula")
        elif gaps:
            translated_n = len(trans) - len(gaps)
            dims["formula_support"] = _dimension_norm("formula_support", "PROXY", f"{translated_n} formula(s) translated; {len(gaps)} formula(s) not single expressions (gap declared): {[g.get('formula_id') for g in gaps]}")
            dims["fields"] = _dimension_norm("fields", "EXACT", "required fields mapped for translated formulas; remaining gaps recorded in capability_gap_report")
        elif failed:
            dims["formula_support"] = _dimension_norm("formula_support", "PROXY", f"{len(failed)} formula validation(s) failed or partial: {[v.get('formula_id') for v in failed]}")
        elif invalid:
            dims["formula_support"] = _dimension_norm("formula_support", "APPROXIMATE", f"{len(invalid)} formula(s) lack valid evidence")
        else:
            approx_reasons = [g for t in trans for g in (t.get("capability_gaps") or [])]
            exact_ok = all((v.get("status") == "PASS") for v in vals) and bool(vals) and not approx_reasons
            if approx_reasons:
                dims["formula_support"] = _dimension_norm("formula_support", "PROXY", f"formula(s) approximated / capability gaps declared: {[g.get('missing') for g in approx_reasons][:4]}")
            else:
                dims["formula_support"] = _dimension_norm(
                    "formula_support", "EXACT" if exact_ok else "APPROXIMATE",
                    "all formulas translated and validated against independent reference" if exact_ok else "formulas translated; some reference/hand checks partial",
                )
            dims["fields"] = _dimension_norm("fields", "EXACT" if exact_ok else "APPROXIMATE", "required fields mapped to canonical QuantLab fields" if exact_ok else "fields mapped; reference validation partial or proxy declared")
    elif plan_cfg.get("requires_formulas", True):
        dims["formula_support"] = _dimension_norm("formula_support", "UNAVAILABLE", "no translated formulas with evidence supplied")
        dims["fields"] = _dimension_norm("fields", "UNAVAILABLE", "no formula evidence")
    # full-text access
    has_file = bool(paper.get("local_file"))
    if not has_file:
        dims["data_licensing_access"] = _dimension_norm("data_licensing_access", "UNAVAILABLE", "complete legal full text not available locally (access blocker recorded; abstract-only is never a formal replication)")
    # long/short requirement
    ls_text = json.dumps(((understanding or {}).get("fields", {}).get("long_short_definition", {}) or {}).get("value")) if understanding else ""
    long_short = bool(plan_cfg.get("long_short", False)) or any(tok in ls_text.lower() for tok in ("long-short", "long short", "short", "loser", "winner minus loser", "winner-minus-loser"))
    if long_short:
        dims["short_capability"] = _dimension_norm("short_capability", "PROXY", "paper needs long-short; local engine is long-only => theoretical long-short computed separately from tradable long-only; short leg is theoretical contribution only")
    elif plan_cfg.get("long_short") is False:
        dims["short_capability"] = _dimension_norm("short_capability", "NOT_APPLICABLE", "long-only paper; no short leg required")
    # fundamentals / model training from explicit planning flags or understanding text
    if plan_cfg.get("requires_fundamentals"):
        dims["financial_coverage"] = _dimension_norm("financial_coverage", "UNAVAILABLE", "paper requires fundamental accounting data unavailable in warehouse")
        dims["fields"] = _dimension_norm("fields", "UNAVAILABLE", "fundamental fields unavailable")
    if plan_cfg.get("uses_ml_model"):
        dims["model_training"] = _dimension_norm("model_training", "UNAVAILABLE", "generic ML model-training operators are unavailable in the Phase 4.1 engine")
    elif plan_cfg.get("model_training"):
        dims["model_training"] = _dimension_norm("model_training", str(plan_cfg["model_training"]).upper(), plan_cfg.get("model_training_note"))
    if plan_cfg.get("intraday"):
        dims["frequency"] = _dimension_norm("frequency", "UNAVAILABLE", "paper requires intraday data; warehouse is daily")
    # explicit, evidence-backed overrides from the paper planning config
    for dim, ov in (plan_cfg.get("dimensions") or {}).items():
        if dim not in DIMENSIONS:
            raise ValueError(f"unknown feasibility dimension {dim!r}")
        if isinstance(ov, str):
            dims[dim] = _dimension_norm(dim, ov, None)
        elif isinstance(ov, dict):
            dims[dim] = _dimension_norm(dim, ov.get("status", dims[dim]["status"]), ov.get("detail") or ov.get("note"))
    # classification
    if any(dims[d]["status"] == "UNAVAILABLE" for d in ("fields", "formula_support", "data_licensing_access")):
        classification = "NOT_FEASIBLE"
    elif plan_cfg.get("extension"):
        classification = "EXTENSION"
    elif not is_local_market:
        classification = "CROSS_MARKET_REPLICATION"
    else:
        core = ("fields", "frequency", "universe", "trading_rules", "costs", "short_capability", "formula_support", "stats_support")
        core_status = {d: dims[d]["status"] for d in core}
        non_core_bad = any(dims[d]["status"] in ("APPROXIMATE", "PROXY") for d in ("sample_length", "history_coverage", "pit_availability", "delisted_coverage", "industry_classification", "financial_coverage", "model_training"))
        if all(v == "EXACT" for v in core_status.values()) and not non_core_bad:
            classification = "EXACT_REPLICATION"
        elif any(v == "PROXY" for v in core_status.values()):
            classification = "CONCEPTUAL_REPLICATION"
        else:
            classification = "CLOSE_REPLICATION"
    # long-short reporting separation (never call theoretical long-short tradable)
    long_short_reporting = {
        "paper_long_short": long_short,
        "report_theoretical_long_short": long_short,
        "report_tradable_long_only": True,
        "report_short_theoretical_contribution": long_short,
        "rule": "When the paper is long-short and the local market is long-only, theoretical long-short (equal-weight quantile spread) and tradable long-only portfolios are reported separately; theoretical long-short is not a tradable strategy.",
    }
    data_gaps = [
        {"dimension": d, "status": dims[d]["status"], "detail": dims[d]["detail"]}
        for d in DIMENSIONS if dims[d]["status"] in ("PROXY", "UNAVAILABLE", "APPROXIMATE")
    ]
    capability_gaps = [
        {"dimension": d, "status": dims[d]["status"], "detail": dims[d]["detail"]}
        for d in DIMENSIONS if dims[d]["status"] in ("PROXY", "UNAVAILABLE")
    ]
    methodology_diff = [
        {"dimension": d, "paper_vs_local": dims[d]["detail"]}
        for d in DIMENSIONS if dims[d]["status"] in ("APPROXIMATE", "PROXY", "UNAVAILABLE")
    ]
    for extra in (plan_cfg.get("methodology_diff") or []):
        if isinstance(extra, dict) and extra.get("dimension") and extra.get("paper_vs_local"):
            methodology_diff.append({"dimension": str(extra["dimension"]), "paper_vs_local": str(extra["paper_vs_local"])})
    return {
        "schema": "phase5_replication_plan_v1",
        "paper_id": paper.get("paper_id"),
        "local_market": LOCAL_MARKET_DEFAULT,
        "local_data_version": plan_cfg.get("data_version"),
        "classification": classification,
        "is_formal_original_market_replication": classification in ("EXACT_REPLICATION", "CLOSE_REPLICATION") and is_local_market,
        "market_matches_local": bool(is_local_market),
        "dimensions": dims,
        "long_short_reporting": long_short_reporting,
        "data_gaps": data_gaps,
        "capability_gaps": capability_gaps,
        "methodology_diff": methodology_diff,
        "planning_notes": plan_cfg.get("notes"),
        "formula_validation_summary": [
            {
                "formula_id": (fv.get("translation") or {}).get("formula_id"),
                "translation_status": (fv.get("translation") or {}).get("status"),
                "validation_status": (fv.get("validation") or {}).get("status"),
            }
            for fv in fvals
        ],
        "created_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "honesty_note": "A cross-market study on A-share data NEVER replicates the paper's original-market result; classification and every dimension gap are preserved in reports.",
    }


def save_plan(registry: PaperRegistry, paper_id: str, plan: dict[str, Any]) -> dict[str, str]:
    d = registry.root / "plans" / paper_id
    d.mkdir(parents=True, exist_ok=True)
    paths = {
        "replication_plan": d / "replication_plan.yaml",
        "data_gap_report": d / "data_gap_report.json",
        "capability_gap_report": d / "capability_gap_report.json",
        "methodology_diff": d / "methodology_diff.json",
    }
    paths["replication_plan"].write_text(yaml.safe_dump(plan, sort_keys=False, allow_unicode=True), encoding="utf-8")
    for key, plan_key in (("data_gap_report", "data_gaps"), ("capability_gap_report", "capability_gaps"), ("methodology_diff", "methodology_diff")):
        payload = plan[plan_key]
        paths[key].write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {k: str(v) for k, v in paths.items()}


def load_plan(registry: PaperRegistry, paper_id: str) -> dict[str, Any] | None:
    p = registry.root / "plans" / paper_id / "replication_plan.yaml"
    if not p.exists():
        return None
    return yaml.safe_load(p.read_text(encoding="utf-8"))


__all__ = ["CLASSIFICATIONS", "DIMENSION_STATUSES", "DIMENSIONS", "build_feasibility", "load_plan", "save_plan"]
